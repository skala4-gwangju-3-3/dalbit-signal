-- 0093_push_roster — 웹 푸시 + 당번표 자동 교대 라우팅 (P10, 2026-12-17)
-- 사용자 지시(12/17): "관리자에게 실시간으로 관리 현황이나 알림을 보내는게 있나?" / "바뀌는 당번도 알아서 스위칭되면서 알림이 알아서 가는 그런 프로세스"
-- 원칙: 더하기만 한다(옛 API 코드가 그대로 동작). 멱등(if not exists / or replace / on conflict). 되돌리기: supabase/rollback/0093_push_roster_down.sql
--   * 새 표: push_subscriptions(기기), resident_pushes(주민 회신 알림 기록), roster_changes(당번표 바꾼 기록)
--   * notifications 에 열 추가(area_id, count, starts_at, ends_at, dedupe_key, push_state, pushed_at) + kind 3종(shift_start·handover·duty_gap)
--   * 함수: roster_used, duty_gaps, roster_tick, push_recipients, push_pending. sla_tick(운영·당번에게도 기한 알림)과 demo_age(+24시간 즉시 인계) 갈음
--   * 예약: dalbit-roster(1분), dalbit-push(20초, 안 되면 1분)

-- 1. 기기(웹 푸시 구독) -----------------------------------------------------
create table if not exists app.push_subscriptions (
  id         bigint generated always as identity primary key,
  endpoint   text not null check (char_length(endpoint) <= 1000 and endpoint ~ '^https://'),
  p256dh     text not null check (char_length(p256dh) <= 200),
  auth       text not null check (char_length(auth) <= 100),
  user_id    uuid references app.profiles(user_id) on delete cascade,  -- 직원 기기
  report_id  uuid references app.reports(id),                          -- 주민 기기(신고 한 건)
  open_path  text check (open_path is null or (char_length(open_path) <= 300 and open_path ~ '^/s/')),
  created_at timestamptz not null default now(),
  last_ok_at timestamptz,
  fail_count integer not null default 0,
  check ((user_id is null) <> (report_id is null))
);
comment on table app.push_subscriptions is '웹 푸시 기기. 직원(user_id) 또는 주민 신고 한 건(report_id) 중 하나만. 이름·전화는 없다';
-- 직원 기기는 endpoint 하나에 주인 한 명(로그인을 바꾸면 주인이 바뀐다). 주민은 같은 휴대폰으로 신고 여러 건을 받을 수 있어 (endpoint, 신고)로 센다.
create unique index if not exists push_subs_staff_endpoint on app.push_subscriptions (endpoint) where user_id is not null;
create unique index if not exists push_subs_resident_endpoint on app.push_subscriptions (endpoint, report_id) where report_id is not null;
create index if not exists push_subs_user_idx on app.push_subscriptions (user_id) where user_id is not null;
create index if not exists push_subs_report_idx on app.push_subscriptions (report_id) where report_id is not null;

-- 2. 주민 회신 알림 기록(같은 회신 두 번 안 보내기) -----------------------------
create table if not exists app.resident_pushes (
  id         bigint generated always as identity primary key,
  report_id  uuid not null references app.reports(id),
  kind       text not null check (kind in ('final','progress')),
  created_at timestamptz not null default now(),
  push_state text check (push_state in ('sending','done','skipped')),
  pushed_at  timestamptz,
  unique (report_id, kind)
);
create index if not exists resident_pushes_pending on app.resident_pushes (id) where push_state is null;

-- 3. 당번표 바꾼 기록(감사) + 근무 칸 만든 시각 --------------------------------
create table if not exists app.roster_changes (
  id         bigint generated always as identity primary key,
  area_id    text not null references app.areas(id),
  from_at    timestamptz not null,
  to_at      timestamptz not null,
  actor_id   uuid,
  reason     text not null check (reason in ('put','demo_reset','seed')),
  before_n   integer not null,
  after_n    integer not null,
  detail     jsonb not null default '{}',
  created_at timestamptz not null default now()
);
alter table app.duty_roster add column if not exists created_at timestamptz not null default now();
create index if not exists duty_roster_area_end_idx on app.duty_roster (area_id, ends_at);

-- 4. 알림 표 열 추가 ----------------------------------------------------------
alter table app.notifications add column if not exists area_id    text references app.areas(id);
alter table app.notifications add column if not exists count      integer;
alter table app.notifications add column if not exists starts_at  timestamptz;
alter table app.notifications add column if not exists ends_at    timestamptz;   -- 내부용(알림 글의 '~02:00'). 응답에는 안 낸다
alter table app.notifications add column if not exists dedupe_key text;
alter table app.notifications add column if not exists push_state text;
alter table app.notifications add column if not exists pushed_at  timestamptz;
alter table app.notifications drop constraint if exists notifications_push_state_check;
alter table app.notifications add constraint notifications_push_state_check check (push_state in ('sending','done','skipped'));
alter table app.notifications drop constraint if exists notifications_kind_check;
alter table app.notifications add constraint notifications_kind_check check (kind in (
  'new_report','ack_overdue','action_overdue','reply_due_4h','reply_due_1h','escalated','zone_alert','review_needed',
  'shift_start','handover','duty_gap'));
-- 신고가 없는 알림(당번 교대 등)은 report_id 가 null 이라 notifications_dedupe 로 못 막는다 → dedupe_key
create unique index if not exists notifications_dedupe_key on app.notifications (dedupe_key) where dedupe_key is not null and voided_at is null;
create index if not exists notifications_push_pending on app.notifications (id) where push_state is null and voided_at is null;
-- 적용 전 알림은 보내지 않는다(30분 안 것도 옛 알림이다). 처음 적용할 때만(다시 돌려도 보낼 것을 건너뛰지 않게).
do $$
begin
  if not exists (select 1 from app.notifications where push_state is not null) then
    update app.notifications set push_state = 'skipped' where push_state is null;
  end if;
end $$;

-- 5. RLS·권한(0004 방식) --------------------------------------------------------
do $$
declare t text;
begin
  foreach t in array array['push_subscriptions','resident_pushes','roster_changes'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('revoke all on app.%I from public', t);
    execute format('revoke all on app.%I from anon, authenticated', t);
    execute format('drop policy if exists %I on app.%I', 'api_' || t, t);
    execute format('create policy %I on app.%I for all to dalbit_api using (true) with check (true)', 'api_' || t, t);
  end loop;
end $$;
grant select, insert, update, delete on app.push_subscriptions, app.resident_pushes to dalbit_api;
grant select, insert on app.roster_changes to dalbit_api;   -- 추가만
grant usage, select on all sequences in schema app to dalbit_api;

-- 6. 스위치(키 3개가 서버 환경 변수에 있어야 실제로 켜진다) ----------------------------
insert into app.settings (key, value, note)
values ('push', '{"enabled": true}', '웹 푸시 스위치. WEB_PUSH_VAPID_PUBLIC_KEY·PRIVATE_KEY·SUBJECT 가 모두 있어야 켜진다')
on conflict (key) do nothing;

-- 7. 당번표 함수 ---------------------------------------------------------------
-- 근무 칸을 쓰는 상권인가: 앞뒤 7일 안에 칸이 하나라도 있으면 true(아니면 그 상권 당번 전원에게 알린다)
create or replace function app.roster_used(p_area text, p_at timestamptz default now())
returns boolean language sql stable set search_path = app, pg_temp as $$
  select exists (select 1 from app.duty_roster d
                  where d.area_id = p_area and d.starts_at < p_at + interval '7 days' and d.ends_at > p_at - interval '7 days')
$$;

-- [p_from, p_to) 와 겹치는 밤(18:00~06:00 KST) 중 근무 칸이 없는 시간. 시작은 자연 경계(18:00 또는 앞 칸 끝)라 매분 바뀌지 않는다.
create or replace function app.duty_gaps(p_area text, p_from timestamptz, p_to timestamptz)
returns table (starts_at timestamptz, ends_at timestamptz)
language sql stable set search_path = app, pg_temp as $$
  with w as (
    select ((g::date + time '18:00') at time zone 'Asia/Seoul') as ws,
           ((g::date + 1 + time '06:00') at time zone 'Asia/Seoul') as we
      from generate_series(((p_from at time zone 'Asia/Seoul')::date - 1)::timestamp,
                           ((p_to at time zone 'Asia/Seoul')::date)::timestamp, interval '1 day') as g
  ), free as (
    select lower(x) as s, upper(x) as e
      from w,
           unnest(tstzmultirange(tstzrange(w.ws, w.we))
                  - coalesce((select range_agg(tstzrange(d.starts_at, d.ends_at)) from app.duty_roster d
                               where d.area_id = p_area and d.starts_at < w.we and d.ends_at > w.ws), '{}'::tstzmultirange)) as x
     where w.we > p_from and w.ws < p_to
  )
  select s, e from free where e > p_from and s < p_to and e - s >= interval '1 minute' order by s
$$;

-- 당번 교대 점검(1분마다). ① 시작 10분 전 shift_start(주·예비 각자) ② 시작 때 미처리 건이 있으면 새 당번에게 handover
-- ③ 근무 칸을 쓰는 상권에서 지금부터 12시간 안 밤 빈 시간이 있으면 운영에게 duty_gap 한 번
create or replace function app.roster_tick(p_now timestamptz default now())
returns integer language plpgsql set search_path = app, pg_temp as $$
declare
  n integer := 0;
  c integer;
  s record;
  a record;
  open_n integer;
begin
  for s in select d.* from app.duty_roster d
            where d.starts_at > p_now and d.starts_at <= p_now + interval '10 minutes'
  loop
    insert into app.notifications (kind, target_user_id, area_id, starts_at, ends_at, dedupe_key)
    select 'shift_start', u.uid, s.area_id, s.starts_at, s.ends_at,
           'shift:' || s.area_id || ':' || extract(epoch from s.starts_at)::bigint || ':' || u.uid
      from (values (s.user_id), (s.backup_user_id)) as u(uid)
     where u.uid is not null
    on conflict do nothing;
    get diagnostics c = row_count;
    n := n + c;
  end loop;

  -- 미리 잡아 둔 칸만(시연 초기화가 '지금부터' 만든 칸은 created_at >= starts_at 이라 빠진다)
  for s in select d.* from app.duty_roster d
            where d.starts_at <= p_now and d.starts_at > p_now - interval '5 minutes' and d.created_at < d.starts_at
  loop
    select count(*)::int into open_n
      from app.reports r join app.v_report_state v on v.id = r.id
     where r.area_id = s.area_id and r.archived_at is null and not r.is_sandbox and not r.is_synthetic
       and r.created_at <= p_now and v.effective_status in ('received','assigned','acked','resolved');
    if open_n >= 1 then
      insert into app.notifications (kind, target_user_id, area_id, starts_at, ends_at, count, dedupe_key)
      values ('handover', s.user_id, s.area_id, s.starts_at, s.ends_at, open_n,
              'handover:' || s.area_id || ':' || extract(epoch from s.starts_at)::bigint)
      on conflict do nothing;
      get diagnostics c = row_count;
      n := n + c;
    end if;
  end loop;

  for a in select distinct d.area_id from app.duty_roster d
            where d.starts_at < p_now + interval '7 days' and d.ends_at > p_now - interval '7 days'
  loop
    insert into app.notifications (kind, target_role, area_id, starts_at, ends_at, dedupe_key)
    select 'duty_gap', 'ops', a.area_id, g.starts_at, g.ends_at,
           'gap:' || a.area_id || ':' || extract(epoch from g.starts_at)::bigint
      from app.duty_gaps(a.area_id, p_now, p_now + interval '12 hours') g
    on conflict do nothing;
    get diagnostics c = row_count;
    n := n + c;
  end loop;
  return n;
end $$;

-- 알림 한 줄의 받는 사람(직원 user_id, 그 사람에게 보일 역할). 빈 결과 = 푸시 안 함(알림함 행만).
-- 규칙(BE_P10_DONE.md 표와 같다)
--   가게(target_store_id) → 그 가게 직원 / 사람(target_user_id) → 그 사람
--   duty → 근무 칸을 쓰면 지금 칸의 주 당번(+ 기한 임박·지남이면 예비). 칸을 쓰는데 지금 비면 당번 전원 + 운영.
--          칸을 안 쓰는 상권이면 그 상권 당번 전원
--   ops  → ack_overdue·action_overdue·escalated·duty_gap·긴급 new_report 만 / gu → escalated 만
--   보관·숨김·가상(합성)·체험 신고는 보내지 않는다
create or replace function app.push_recipients(p_id bigint, p_now timestamptz default now())
returns table (user_id uuid, role text)
language plpgsql stable set search_path = app, pg_temp as $$
declare
  nt     app.notifications;
  rp     app.reports;
  v_area text;
  sh     app.duty_roster;
  used   boolean;
begin
  select * into nt from app.notifications x where x.id = p_id;
  if not found or nt.voided_at is not null then return; end if;
  if nt.report_id is not null then
    select * into rp from app.reports x where x.id = nt.report_id;
    if not found or rp.archived_at is not null or rp.is_sandbox or rp.is_synthetic or rp.status = 'hidden' then return; end if;
    -- 자동 시험(qa/·api/tests)이 만든 신고는 글 앞에 '[QA시험]' 이 붙는다 → 실제 기기를 울리지 않는다
    if rp.text_masked like '[QA시험]%' then return; end if;
    v_area := rp.area_id;
  else
    v_area := nt.area_id;
  end if;

  if nt.target_store_id is not null then
    return query select p.user_id, 'merchant'::text from app.profiles p
                  where p.store_id = nt.target_store_id and p.active and p.role = 'merchant';
  end if;
  if nt.target_user_id is not null then
    return query select p.user_id, p.role::text from app.profiles p where p.user_id = nt.target_user_id and p.active;
  end if;
  if v_area is null then return; end if;

  if nt.target_role = 'duty' then
    used := app.roster_used(v_area, p_now);
    if used then
      select * into sh from app.duty_roster d
       where d.area_id = v_area and d.starts_at <= p_now and d.ends_at > p_now
       order by d.starts_at desc limit 1;
    end if;
    if used and sh.id is not null then
      return query select p.user_id, 'duty'::text from app.profiles p
                    where p.active and p.role = 'duty'
                      and (p.user_id = sh.user_id
                           or (nt.kind in ('ack_overdue','action_overdue','reply_due_1h') and p.user_id = sh.backup_user_id));
    else
      return query select p.user_id, 'duty'::text from app.profiles p
                    where p.active and p.role = 'duty' and v_area = any(p.area_ids);
      if used then  -- 근무 칸을 쓰는데 지금 빈 시간: 운영도 함께
        return query select p.user_id, 'ops'::text from app.profiles p
                      where p.active and p.role = 'ops' and v_area = any(p.area_ids);
      end if;
    end if;
  elsif nt.target_role = 'ops' then
    if nt.kind in ('ack_overdue','action_overdue','escalated','duty_gap') or (nt.kind = 'new_report' and rp.urgency = 'urgent') then
      return query select p.user_id, 'ops'::text from app.profiles p
                    where p.active and p.role = 'ops' and v_area = any(p.area_ids);
    end if;
  elsif nt.target_role = 'gu' then
    if nt.kind = 'escalated' then
      return query select p.user_id, 'gu'::text from app.profiles p
                    where p.active and p.role = 'gu' and v_area = any(p.area_ids);
    end if;
  end if;
end $$;

-- 보낼 것이 있는가(예약 작업이 이게 true 일 때만 API 를 부른다 → 빈 호출로 함수 시간을 쓰지 않는다)
create or replace function app.push_pending()
returns boolean language sql stable set search_path = app, pg_temp as $$
  select coalesce((app.setting('push')->>'enabled')::boolean, false)
     and (exists (select 1 from app.notifications where push_state is null and voided_at is null and created_at > now() - interval '30 minutes')
          or exists (select 1 from app.resident_pushes where push_state is null and created_at > now() - interval '30 minutes'))
$$;

-- 8. 기한 점검: 열람 기한 지남은 운영에게도, 조치 기한 지남은 당번에게도, 자동 인계는 운영에게도 알린다 ----
create or replace function app.sla_tick(p_report_id uuid default null, p_now timestamptz default now())
returns integer language plpgsql set search_path = app, pg_temp as $$
declare
  r   record;
  n   integer := 0;
  eff timestamptz;
begin
  for r in
    select * from app.reports
     where archived_at is null and not is_sandbox
       and status in ('received','assigned','acked','resolved')
       and (p_report_id is null or id = p_report_id)
     for update skip locked
  loop
    eff := p_now + make_interval(mins => r.demo_shift_min);
    if r.acked_at is null and eff > r.ack_due_at then
      n := n + app.notify(r.id, 'ack_overdue', 'duty');
      n := n + app.notify(r.id, 'ack_overdue', 'ops');
    end if;
    if r.resolved_at is null and eff > r.action_due_at then
      n := n + app.notify(r.id, 'action_overdue', 'ops');
      n := n + app.notify(r.id, 'action_overdue', 'duty');
    end if;
    if r.replied_at is null and eff > r.reply_due_at - interval '4 hours' then
      n := n + app.notify(r.id, 'reply_due_4h', 'duty');
    end if;
    if r.replied_at is null and eff > r.reply_due_at - interval '1 hour' then
      n := n + app.notify(r.id, 'reply_due_1h', 'duty');
    end if;
    if r.replied_at is null and eff > r.reply_due_at then
      update app.reports set status = 'escalated', escalated_at = p_now, updated_at = p_now, version = version + 1
       where id = r.id;
      insert into app.report_events (report_id, type, actor_role, detail)
      values (r.id, 'auto_escalated', 'system', jsonb_build_object('demo_shift_min', r.demo_shift_min));
      n := n + 1 + app.notify(r.id, 'escalated', 'gu');
      n := n + app.notify(r.id, 'escalated', 'ops');
    end if;
  end loop;
  return n;
end $$;

-- 9. 시연 시간 이동: +24시간(1441분)은 '최종 회신 없이 하루가 지남'을 보여 주는 단추다.
--    P9 운영 QA 실패 원인: 시연 신고에 누가 '진행 안내'를 먼저 보내 두면 replied_at 이 차서 sla_tick 이 인계하지 않았다
--    (진짜 신고의 기한 규칙 — 진행 안내도 첫 회신으로 친다 — 은 그대로 둔다). 시연 신고만, 최종 회신이 없으면 바로 인계한다.
create or replace function app.demo_age(p_report uuid, p_minutes integer, p_actor uuid default null)
returns app.reports language plpgsql set search_path = app, pg_temp as $$
declare r app.reports;
begin
  if not coalesce((app.setting('demo')->>'enabled')::boolean, false) then
    raise exception 'demo_disabled' using errcode = 'P0002';
  end if;
  select * into r from app.reports where id = p_report for update;
  if not found then raise exception 'not_found' using errcode = 'P0002'; end if;
  if not r.is_demo_case then raise exception 'not_demo_case' using errcode = 'P0001'; end if;
  if p_minutes not in (0, 1200, 1441) then raise exception 'bad_minutes' using errcode = '22023'; end if;

  if p_minutes = 0 then
    update app.notifications set voided_at = now()
     where report_id = p_report and voided_at is null
       and kind in ('ack_overdue','action_overdue','reply_due_4h','reply_due_1h','escalated');
    update app.reports
       set demo_shift_min = 0,
           status = case when status = 'escalated' then 'assigned'::app.report_status else status end,
           escalated_at = null, updated_at = now(), version = version + 1
     where id = p_report;
    insert into app.report_events (report_id, type, actor_role, actor_id, detail)
    values (p_report, 'demo_reverted', 'ops', p_actor, '{}');
  else
    update app.reports set demo_shift_min = p_minutes, updated_at = now(), version = version + 1 where id = p_report;
    insert into app.report_events (report_id, type, actor_role, actor_id, detail)
    values (p_report, 'demo_aged', 'ops', p_actor, jsonb_build_object('minutes', p_minutes));
    perform app.sla_tick(p_report);
    if p_minutes = 1441 then
      select * into r from app.reports where id = p_report;
      if r.status in ('received','assigned','acked','resolved')
         and not exists (select 1 from app.replies x where x.report_id = p_report and x.approved_at is not null
                                                     and coalesce(x.approved_kind, 'final') = 'final') then
        update app.reports set status = 'escalated', escalated_at = now(), updated_at = now(), version = version + 1
         where id = p_report;
        insert into app.report_events (report_id, type, actor_role, detail)
        values (p_report, 'auto_escalated', 'system', jsonb_build_object('demo_shift_min', p_minutes, 'progress_only', true));
        perform app.notify(p_report, 'escalated', 'gu');
        perform app.notify(p_report, 'escalated', 'ops');
      end if;
    end if;
  end if;
  select * into r from app.reports where id = p_report;
  return r;
end $$;

grant execute on function app.roster_used(text, timestamptz), app.duty_gaps(text, timestamptz, timestamptz),
  app.roster_tick(timestamptz), app.push_recipients(bigint, timestamptz), app.push_pending(),
  app.sla_tick(uuid, timestamptz), app.demo_age(uuid, integer, uuid) to dalbit_api;

-- 10. 예약 작업 -----------------------------------------------------------------
do $$
begin
  if not exists (select 1 from pg_extension where extname = 'pg_cron') then
    raise notice 'pg_cron 이 꺼져 있다: 당번 교대·푸시 예약을 건너뛴다';
    return;
  end if;
  perform cron.schedule('dalbit-roster', '* * * * *', $c$select app.roster_tick()$c$);
  if exists (select 1 from pg_extension where extname = 'pg_net') then
    begin
      -- pg_cron 1.5+ 는 초 단위('20 seconds')를 받는다. 안 되면 1분.
      perform cron.schedule('dalbit-push', '20 seconds',
        $c$select app.call_internal('/api/internal/push/dispatch', '{}'::jsonb, 15000) where app.push_pending()$c$);
    exception when others then
      raise notice 'pg_cron 초 단위 예약 실패(%): 1분으로', sqlerrm;
      perform cron.schedule('dalbit-push', '* * * * *',
        $c$select app.call_internal('/api/internal/push/dispatch', '{}'::jsonb, 15000) where app.push_pending()$c$);
    end;
  end if;
end $$;
