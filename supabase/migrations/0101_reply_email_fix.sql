-- 0101_reply_email_fix — 0100(처음 판)이 이미 적용된 DB 를 새 0100 과 같게 맞춘다 (2026-12-19)
-- create table if not exists 는 이미 있는 표의 제약을 바꾸지 않으므로 여기서 직접 바꾼다. 멱등(여러 번 돌려도 같음).
--   * report_contacts.email 허용 글자 check 교체
--   * mail_outbox.reply_id 외래키: on delete set null → cascade
--   * mail_pending·mail_purge: 0100 의 새 정의
-- 되돌리기: 스위치만 끄면 된다(supabase/rollback/0100_reply_email_off.sql). 제약을 옛 것으로 되돌릴 필요는 없다.

-- 1. 이메일 허용 글자 (API·웹과 같은 식). 기존 행이 어기면 여기서 멈춘다(트랜잭션 전체 취소)
alter table app.report_contacts drop constraint if exists report_contacts_email_check;
alter table app.report_contacts add constraint report_contacts_email_check
  check (char_length(email) between 6 and 254
         and email ~ '^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$');

-- 2. 회신 글이 지워지면 보낼 메일 대기도 같이
alter table app.mail_outbox drop constraint if exists mail_outbox_reply_id_fkey;
alter table app.mail_outbox add constraint mail_outbox_reply_id_fkey
  foreign key (reply_id) references app.replies(id) on delete cascade;

-- 3. 함수 (0100 의 5절과 같음)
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
