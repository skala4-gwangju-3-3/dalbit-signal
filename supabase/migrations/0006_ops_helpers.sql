-- 0006 운영 보조 함수(P3-BE). 되돌리기: drop function app.cron_status(); drop function app.cron_http_recent(integer);
-- 예약 작업의 마지막 실행과 상태를 운영 화면에 보인다. cron·net 스키마는 dalbit_api 가 직접 못 읽으므로 security definer 로 감싼다.
create or replace function app.cron_status()
returns table (job text, last_run_at timestamptz, last_status text)
language sql stable security definer set search_path = app, cron, pg_temp as $$
  select j.jobname::text,
         (select max(d.start_time) from cron.job_run_details d where d.jobid = j.jobid),
         (select d.status::text from cron.job_run_details d where d.jobid = j.jobid order by d.start_time desc limit 1)
    from cron.job j where j.active order by j.jobname
$$;
revoke all on function app.cron_status() from public, anon, authenticated;
grant execute on function app.cron_status() to dalbit_api;

-- pg_net 응답(주소 호출 결과) 최근 N건: 상태 코드만(본문 없음).
create or replace function app.cron_http_recent(p_limit integer default 20)
returns table (id bigint, status_code integer, created timestamptz, timed_out boolean)
language sql stable security definer set search_path = app, net, pg_temp as $$
  select r.id, r.status_code, r.created, r.timed_out from net._http_response r order by r.id desc limit least(greatest(p_limit, 1), 200)
$$;
revoke all on function app.cron_http_recent(integer) from public, anon, authenticated;
grant execute on function app.cron_http_recent(integer) to dalbit_api;
