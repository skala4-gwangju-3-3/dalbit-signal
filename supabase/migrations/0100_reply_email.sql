-- 0100_reply_email — 민원인 회신 메일 (2026-12-19)
-- 민원인이 접수할 때 적은 이메일(선택)로 접수 확인·진행 안내·최종 회신·지자체 이관을 보낸다.
-- 원칙: 더하기만 한다(옛 API 코드가 그대로 동작). 멱등(if not exists / or replace / on conflict). 되돌리기: supabase/rollback/0100_reply_email_off.sql → 40초 뒤 0100_reply_email_down.sql
--   * 스위치: app.settings features.reply_email (기본 false). 꺼져 있으면 API 가 연락처를 저장하지 않아 두 표는 비어 있고 트리거는 아무 일도 안 한다.
--   * 새 표: report_contacts(이메일 — 개인정보는 이 표에만), mail_outbox(보낼 메일 대기. 주소·본문 없음)
--   * 트리거: 연락처 저장 → '접수 확인', 회신 승인 → '진행 안내'·'최종 회신', 상태가 지자체 이관으로 → '지자체 이관' 대기를 넣는다
--   * 함수: mail_enqueue(트리거), mail_pending, mail_purge. 예약: dalbit-mail(1분, 보낼 것이 있을 때만), dalbit-mail-purge(1시간)

-- 1. 연락처 ---------------------------------------------------------------------
create table if not exists app.report_contacts (
  report_id  uuid primary key references app.reports(id) on delete cascade,
  -- 허용 글자만(API·웹과 같은 식). 따옴표·쉼표·괄호·= 같은 글자가 든 주소는 메일 머리줄을 깨뜨린다
  email      text not null check (char_length(email) between 6 and 254 and email ~ '^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$'),
  consent_at timestamptz not null default now(),
  purge_at   timestamptz not null default now() + interval '30 days'
);
comment on table app.report_contacts is '민원인이 회신 받으려고 적은 이메일. 동의한 민원만. 최종 회신 7일 뒤(회신이 없어도 접수 30일 뒤) 지운다. 공개 조회·직원 응답·로그·AI 호출에 넣지 않는다';
create index if not exists report_contacts_purge_idx on app.report_contacts (purge_at);

-- 2. 보낼 메일 대기 ---------------------------------------------------------------
create table if not exists app.mail_outbox (
  id          bigint generated always as identity primary key,
  report_id   uuid not null references app.reports(id) on delete cascade,
  kind        text not null check (kind in ('received','progress','final','escalated')),
  reply_id    uuid references app.replies(id) on delete cascade,    -- progress·final 의 회신 글(글이 지워지면 대기도 같이)
  created_at  timestamptz not null default now(),
  state       text check (state in ('sending','done','failed','skipped')),   -- null = 보낼 차례를 기다림
  attempts    integer not null default 0,
  next_try_at timestamptz not null default now(),
  claimed_at  timestamptz,
  sent_at     timestamptz,
  last_error  text check (char_length(last_error) <= 80)            -- 오류 종류 이름만(주소·본문 없음)
);
comment on table app.mail_outbox is '민원인에게 보낼 메일 대기·기록. 주소와 본문은 없다(보낼 때 report_contacts·replies 에서 읽는다)';
-- 같은 민원·같은 종류·같은 회신 글은 한 번만
create unique index if not exists mail_outbox_once
  on app.mail_outbox (report_id, kind, coalesce(reply_id, '00000000-0000-0000-0000-000000000000'::uuid));
create index if not exists mail_outbox_pending on app.mail_outbox (next_try_at) where state is null;
create index if not exists mail_outbox_report_idx on app.mail_outbox (report_id);

-- 3. 권한(0004 와 같은 규칙: RLS 켜고 dalbit_api 만) --------------------------------
do $$
declare t text;
begin
  foreach t in array array['report_contacts','mail_outbox']
  loop
    execute format('alter table app.%I enable row level security', t);
    execute format('revoke all on app.%I from public', t);
    execute format('revoke all on app.%I from anon, authenticated', t);
    execute format('drop policy if exists %I on app.%I', 'api_' || t, t);
    execute format('create policy %I on app.%I for all to dalbit_api using (true) with check (true)', 'api_' || t, t);
  end loop;
end $$;
grant select, insert, update, delete on app.report_contacts, app.mail_outbox to dalbit_api;
grant usage, select on all sequences in schema app to dalbit_api;

-- 4. 대기 넣기(트리거) -------------------------------------------------------------
-- API 코드가 아니라 DB 에 둔다: 자동 이관(sla_tick)·수동 이관·묶음 회신이 모두 같은 길을 지난다.
-- security definer + 예외 삼키기: 누가(어떤 역할이) 회신·상태를 바꾸든, 메일 대기를 못 넣는 일이 접수·회신 승인·이관을 실패시키지 않는다.
create or replace function app.mail_enqueue() returns trigger
language plpgsql security definer set search_path = app, pg_temp as $$
begin
  if tg_table_name = 'report_contacts' then
    insert into app.mail_outbox (report_id, kind) values (new.report_id, 'received') on conflict do nothing;
  elsif tg_table_name = 'replies' then
    if exists (select 1 from app.report_contacts c where c.report_id = new.report_id) then
      insert into app.mail_outbox (report_id, kind, reply_id)
      values (new.report_id, coalesce(new.approved_kind, 'final'), new.id) on conflict do nothing;
      if coalesce(new.approved_kind, 'final') = 'final' then   -- 최종 회신 7일 뒤 지운다
        update app.report_contacts set purge_at = least(purge_at, now() + interval '7 days') where report_id = new.report_id;
      end if;
    end if;
  elsif tg_table_name = 'reports' then
    if new.status = 'escalated' then
      insert into app.mail_outbox (report_id, kind)
      select new.id, 'escalated' where exists (select 1 from app.report_contacts c where c.report_id = new.id)
      on conflict do nothing;
    elsif new.status = 'hidden' then   -- 숨긴 민원에는 회신하지 않는다 → 주소도 바로 지울 대상
      update app.report_contacts set purge_at = now() where report_id = new.id;
    end if;
  end if;
  return null;
exception when others then
  raise warning 'mail_enqueue 건너뜀(%): %', tg_table_name, sqlstate;
  return null;
end $$;
revoke all on function app.mail_enqueue() from public;

drop trigger if exists mail_enqueue_contact on app.report_contacts;
create trigger mail_enqueue_contact after insert on app.report_contacts
  for each row execute function app.mail_enqueue();
drop trigger if exists mail_enqueue_reply on app.replies;
create trigger mail_enqueue_reply after insert or update of approved_at on app.replies
  for each row when (new.approved_at is not null) execute function app.mail_enqueue();
drop trigger if exists mail_enqueue_status on app.reports;
create trigger mail_enqueue_status after update of status on app.reports
  for each row when (new.status is distinct from old.status and new.status in ('escalated','hidden'))
  execute function app.mail_enqueue();

-- 5. 보낼 것이 있나 · 기한 지난 주소 지우기 -------------------------------------------
-- 스위치가 꺼져 있거나 하루 넘은 대기만 남았으면 API 를 부르지 않는다
create or replace function app.mail_pending() returns boolean
language sql stable set search_path = app, pg_temp as $$
  select coalesce((app.setting('features')->>'reply_email')::boolean, false)
     and exists (select 1 from app.mail_outbox
                  where created_at > now() - interval '24 hours'
                    and ((state is null and next_try_at <= now())
                      or (state = 'sending' and claimed_at < now() - interval '5 minutes')))
$$;

create or replace function app.mail_purge() returns integer
language plpgsql set search_path = app, pg_temp as $$
declare n integer;
begin
  delete from app.report_contacts where purge_at <= now();
  get diagnostics n = row_count;
  -- 주소가 지워져 못 보내게 됐거나 하루 넘게 못 보낸 대기는 닫는다(맡은 채 멈춘 것 포함). 30일 지난 기록은 지운다
  update app.mail_outbox o set state = 'skipped'
   where (o.state is null or (o.state = 'sending' and o.claimed_at < now() - interval '5 minutes'))
     and (o.created_at <= now() - interval '24 hours'
          or not exists (select 1 from app.report_contacts c where c.report_id = o.report_id));
  delete from app.mail_outbox where created_at < now() - interval '30 days';
  return n;
end $$;

grant execute on function app.mail_pending(), app.mail_purge() to dalbit_api;

-- 6. 스위치(기본 꺼짐). 켜기: update app.settings set value = jsonb_set(value, '{reply_email}', 'true') where key = 'features';
update app.settings set value = value || '{"reply_email": false}'::jsonb
 where key = 'features' and not (value ? 'reply_email');

-- 7. 예약 작업 -------------------------------------------------------------------
do $$
begin
  if not exists (select 1 from pg_extension where extname = 'pg_cron') then
    raise notice 'pg_cron 이 꺼져 있다: 메일 발송·주소 삭제 예약을 건너뛴다';
    return;
  end if;
  perform cron.schedule('dalbit-mail-purge', '23 * * * *', $c$select app.mail_purge()$c$);
  if exists (select 1 from pg_extension where extname = 'pg_net') then
    -- 접수·회신 승인 요청 안에서 바로 보내고, 그때 못 보낸 것과 다시 보낼 것을 여기서 챙긴다
    perform cron.schedule('dalbit-mail', '* * * * *',
      $c$select app.call_internal('/api/internal/mail/dispatch', '{}'::jsonb, 20000) where app.mail_pending()$c$);
  end if;
end $$;
