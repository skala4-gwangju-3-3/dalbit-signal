-- 0003_functions_triggers — contracts/schema.sql §6~§7 를 그대로 옮긴 파일(계약 원본은 contracts/schema.sql). 손으로 고치지 않는다.
-- §6 함수 -------------------------------------------------------------
create or replace function app.setting(p_key text) returns jsonb
language sql stable set search_path = app, pg_temp as $$
  select value from app.settings where key = p_key
$$;

-- 기한 계산(단일 출처). 밤 쉬는 시간이 켜져 있고 접수가 그 안이면 열람·조치 기한은 끝 시각(09:00 KST)부터 센다.
-- 회신 기한은 언제나 접수 + reply_min. 긴급도 low 는 normal 과 같다.
create or replace function app.due_times(p_created timestamptz, p_urgency app.urgency,
  out ack_due timestamptz, out action_due timestamptz, out reply_due timestamptz)
language plpgsql stable set search_path = app, pg_temp as $$
declare
  s      jsonb := app.setting('sla');
  nr     jsonb := app.setting('night_rule');
  base   timestamptz := p_created;
  loc    timestamp := p_created at time zone 'Asia/Seoul';
  urgent boolean := (p_urgency = 'urgent');
begin
  if coalesce((nr->>'enabled')::boolean, false)
     and loc::time >= (nr->>'start')::time and loc::time < (nr->>'end')::time then
    base := (loc::date + (nr->>'end')::time) at time zone 'Asia/Seoul';
  end if;
  ack_due    := base + make_interval(mins => (s->>(case when urgent then 'ack_urgent_min' else 'ack_min' end))::int);
  action_due := base + make_interval(mins => (s->>(case when urgent then 'action_urgent_min' else 'action_min' end))::int);
  reply_due  := p_created + make_interval(mins => (s->>'reply_min')::int);
end $$;

-- 알림 한 줄(중복이면 0)
create or replace function app.notify(p_report uuid, p_kind text, p_role text, p_store uuid default null,
                                      p_user uuid default null)
returns integer language plpgsql set search_path = app, pg_temp as $$
declare n integer;
begin
  insert into app.notifications (report_id, kind, target_role, target_store_id, target_user_id)
  values (p_report, p_kind, p_role, p_store, p_user)
  on conflict do nothing;
  get diagnostics n = row_count;
  return n;
end $$;

-- 기한 점검(단일 출처). '따질 시각' = p_now + 그 신고의 demo_shift_min. 전체 시계를 옮기는 설정은 없다.
-- cron 이 1분마다 부르고, API 도 목록·상세를 읽기 전에 부른다(스케줄러가 멈춰도 같은 결과).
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
    end if;
    if r.resolved_at is null and eff > r.action_due_at then
      n := n + app.notify(r.id, 'action_overdue', 'ops');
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
    end if;
  end loop;
  return n;
end $$;

-- 시연 시간 이동(시연 신고 한 건만). 0 이면 되돌리기.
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
  end if;
  select * into r from app.reports where id = p_report;
  return r;
end $$;

-- 고정 창 속도 제한. allowed=false 면 retry_after_s 뒤에 다시.
create or replace function app.rl_hit(p_key text, p_window_s integer, p_limit integer,
  out allowed boolean, out remaining integer, out retry_after_s integer)
language plpgsql set search_path = app, pg_temp as $$
declare
  ws timestamptz := to_timestamp(floor(extract(epoch from now()) / p_window_s) * p_window_s);
  c  integer;
begin
  insert into app.rate_limits (key, window_s, window_start, count) values (p_key, p_window_s, ws, 1)
  on conflict (key, window_s, window_start) do update set count = app.rate_limits.count + 1
  returning count into c;
  allowed := c <= p_limit;
  remaining := greatest(p_limit - c, 0);
  retry_after_s := case when allowed then 0
                        else ceil(extract(epoch from (ws + make_interval(secs => p_window_s) - now())))::int end;
end $$;

-- AI 비용 상한. env<>'prod' 는 누적 dev_total_cap_usd(기본 1.00) 하드 스톱.
-- prod 는 하루·전체 상한. 상한을 올리는 것은 사용자 승인 사항(settings.ai_budget 수정 기록이 남는다).
create or replace function app.ai_budget_ok(p_env text, p_est_usd numeric)
returns boolean language plpgsql set search_path = app, pg_temp as $$
declare
  b     jsonb := app.setting('ai_budget');
  spent numeric;
  day0  timestamptz := date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul';
begin
  perform pg_advisory_xact_lock(hashtext('dalbit_ai_budget'));
  if p_env = 'prod' then
    select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env = 'prod' and created_at >= day0;
    if spent + p_est_usd > (b->>'prod_daily_cap_usd')::numeric then return false; end if;
    if (select count(*) from app.ai_calls where env = 'prod' and created_at >= day0)
       >= coalesce((b->>'prod_daily_max_calls')::int, 2000) then return false; end if;
    select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env = 'prod';
    return spent + p_est_usd <= (b->>'prod_total_cap_usd')::numeric;
  end if;
  select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env <> 'prod';
  return spent + p_est_usd <= (b->>'dev_total_cap_usd')::numeric;
end $$;

-- 매시 정리: 기기 해시 24시간, 속도 제한 2일, 체험 1일
create or replace function app.purge_ephemeral() returns jsonb
language plpgsql set search_path = app, pg_temp as $$
declare a int; b int; c int; d int;
begin
  update app.reports set device_hash = null where device_hash is not null and created_at < now() - interval '24 hours';
  get diagnostics a = row_count;
  delete from app.rate_limits where window_start < now() - interval '2 days';
  get diagnostics b = row_count;
  update app.reports set archived_at = now() where is_sandbox and archived_at is null and created_at < now() - interval '1 day';
  get diagnostics c = row_count;
  delete from app.team_devices where expires_at < now();
  get diagnostics d = row_count;
  return jsonb_build_object('device_hash_cleared', a, 'rate_limits_deleted', b, 'sandbox_archived', c, 'devices_expired', d);
end $$;

-- 읽을 때 계산하는 상태(스케줄러가 멈춰도 화면이 맞게)
create or replace view app.v_report_state with (security_invoker = true) as
select r.id,
       r.status,
       now() + make_interval(mins => r.demo_shift_min) as eff_now,
       case when r.status in ('received','assigned','acked','resolved') and r.replied_at is null
                 and now() + make_interval(mins => r.demo_shift_min) > r.reply_due_at
            then 'escalated'::app.report_status else r.status end as effective_status,
       floor(extract(epoch from r.ack_due_at    - (now() + make_interval(mins => r.demo_shift_min))))::int as ack_remaining_s,
       floor(extract(epoch from r.action_due_at - (now() + make_interval(mins => r.demo_shift_min))))::int as action_remaining_s,
       floor(extract(epoch from r.reply_due_at  - (now() + make_interval(mins => r.demo_shift_min))))::int as reply_remaining_s
  from app.reports r;

-- 실시간 자료 수집 기간(/about/data)
create or replace view app.v_data_coverage with (security_invoker = true) as
select kind as source_id, min(fetched_at) as period_from, max(fetched_at) as period_to, count(*) as rows
  from app.city_snapshots group by kind;

-- 구역 → 가장 가까운 유효 S-DoT 센서(300m 안)
create or replace view app.v_zone_sensor with (security_invoker = true) as
select z.id as zone_id, s.id as sensor_id,
       round(extensions.st_distance(z.geom::extensions.geography, s.geom::extensions.geography))::int as distance_m
  from app.zones z
  join lateral (
        select s.* from app.sdot_sensors s
         where not s.excluded
           and extensions.st_dwithin(z.geom::extensions.geography, s.geom::extensions.geography, 300)
         order by extensions.st_distance(z.geom::extensions.geography, s.geom::extensions.geography)
         limit 1) s on true;

-- 구역별 영업 중 음식점 수
create or replace view app.v_zone_restaurants with (security_invoker = true) as
select z.id as zone_id, count(p.mgtno)::int as open_restaurants
  from app.zones z
  left join app.permit_restaurants p on extensions.st_contains(z.geom, p.geom)
 group by z.id;

-- §7 트리거 -----------------------------------------------------------
create or replace function app.tg_forbid_change() returns trigger
language plpgsql as $$
begin
  raise exception '% 표는 추가만 할 수 있습니다', tg_table_name using errcode = '42501';
end $$;
create trigger report_events_append_only before update or delete on app.report_events
  for each row execute function app.tg_forbid_change();

create or replace function app.tg_signals_freeze() returns trigger
language plpgsql as $$
begin
  if old.run = 'daily_15' then
    raise exception '15시 고정 예보는 바꿀 수 없습니다' using errcode = '42501';
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger signals_daily_freeze before update or delete on app.signals
  for each row execute function app.tg_signals_freeze();

create or replace function app.tg_touch() returns trigger
language plpgsql as $$
begin
  new.updated_at := greatest(new.updated_at, now());
  return new;
end $$;
create trigger reports_touch before update on app.reports for each row execute function app.tg_touch();

-- 상태 전이 안전망(API 가 먼저 검사하고 409 를 낸다. 이것은 두 번째 그물)
create or replace function app.tg_status_guard() returns trigger
language plpgsql as $$
declare ok boolean;
begin
  if new.status = old.status then return new; end if;
  ok := (old.status, new.status) in (
    ('received','assigned'), ('received','acked'), ('assigned','acked'), ('acked','resolved'),
    ('resolved','replied'), ('escalated','replied'),
    ('acked','assigned'), ('resolved','acked'),                         -- 되돌리기
    ('received','escalated'), ('assigned','escalated'), ('acked','escalated'), ('resolved','escalated'),
    ('received','hidden'), ('assigned','hidden'), ('acked','hidden'), ('resolved','hidden'),
    ('replied','hidden'), ('escalated','hidden'));
  if not ok and old.status = 'escalated' and new.status = 'assigned' and old.is_demo_case then
    ok := true;                                                          -- 시연 되돌리기만
  end if;
  if not ok then
    raise exception '허용되지 않는 상태 전이 % → %', old.status, new.status using errcode = '23514';
  end if;
  return new;
end $$;
create trigger reports_status_guard before update of status on app.reports
  for each row execute function app.tg_status_guard();

