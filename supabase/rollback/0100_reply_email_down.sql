-- 0100 되돌리기: 회신 메일 표·트리거·함수·예약을 없앤다. 저장된 이메일도 같이 지워진다.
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
update app.settings set value = value - 'reply_email' where key = 'features';
