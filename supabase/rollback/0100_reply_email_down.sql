-- 0100 되돌리기 2/2: 회신 메일 표·트리거·함수·예약을 없앤다. 저장된 이메일도 같이 지워진다.
-- 먼저 0100_reply_email_off.sql 로 스위치를 지우고 40초 뒤에 돌린다. 스위치가 남아 있거나 방금 바뀌었으면 여기서 멈춘다:
-- 켜진 줄 아는 API 가(설정 캐시 30초) 없는 표를 읽으면 직원 조치·이메일 적은 접수가 실패하기 때문이다.
-- 한 트랜잭션(psql -1, SQL 편집기)으로 돌려도 된다.
do $$
begin
  if exists (select 1 from app.settings where key = 'features'
              and (value ? 'reply_email' or updated_at > now() - interval '40 seconds')) then
    raise exception '먼저 0100_reply_email_off.sql 을 돌리고 40초 뒤에 다시 실행한다';
  end if;
end $$;
do $$
begin
  if exists (select 1 from pg_extension where extname = 'pg_cron') then
    perform cron.unschedule(jobname) from cron.job where jobname in ('dalbit-mail', 'dalbit-mail-purge');
  end if;
end $$;
drop trigger if exists mail_enqueue_reply on app.replies;
drop trigger if exists mail_enqueue_status on app.reports;
drop table if exists app.mail_outbox;
drop table if exists app.report_contacts;   -- mail_enqueue_contact 트리거도 같이 없어진다
drop function if exists app.mail_enqueue();
drop function if exists app.mail_pending();
drop function if exists app.mail_purge();
