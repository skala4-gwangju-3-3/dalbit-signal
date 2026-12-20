-- 0108 되돌리기: call_internal 은 0005 판(우회 헤더 없음), cron_status 는 0006 판, push_pending 은 0093 판, purge_ephemeral 은 0107 판으로.
-- 주의: 0109 가 적용돼 있으면 이 롤백이 purge_ephemeral 을 0107 판으로 덮어 idem 정리(idem_cleared)도 빠진다. 0108 만 되돌릴 때는 0109 롤백 → 이 파일 → (0109 를 유지하려면) 0109 다시 적용 순으로 한다.
-- tg_touch 는 0003 판(건너뜀 스위치 없음)으로, 체험 삭제 실패 표시(app.settings 'purge_sandbox_failed')는 지운다.
-- 새 함수·인덱스·정리 예약을 지운다. 이미 지워진 실행 기록·한도 행은 돌아오지 않는다. Vault 'dalbit_vercel_bypass' 는 건드리지 않는다.
-- 장애 중에 돌리는 파일이다: drop index 가 notifications 의 긴 트랜잭션 뒤에 줄 서서 접수의 알림 INSERT 까지 막지 않도록 3초 뒤 오류로 멈춘다(멱등이라 다시 적용하면 된다).
set lock_timeout = '3s';
create or replace function app.call_internal(p_path text, p_body jsonb default '{}', p_timeout_ms integer default 25000)
returns bigint language plpgsql security definer set search_path = app, pg_temp as $$
declare base text; secret text;
begin
  select decrypted_secret into base   from vault.decrypted_secrets where name = 'dalbit_api_base';
  select decrypted_secret into secret from vault.decrypted_secrets where name = 'dalbit_internal_secret';
  if base is null or secret is null then
    raise warning 'vault 비밀 없음: dalbit_api_base / dalbit_internal_secret';
    return null;
  end if;
  return net.http_post(
    url := base || p_path,
    body := p_body,
    headers := jsonb_build_object('Content-Type', 'application/json', 'X-Internal-Secret', secret),
    timeout_milliseconds := p_timeout_ms);
end $$;
revoke all on function app.call_internal(text, jsonb, integer) from public, dalbit_api;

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

create or replace function app.push_pending()
returns boolean language sql stable set search_path = app, pg_temp as $$
  select coalesce((app.setting('push')->>'enabled')::boolean, false)
     and (exists (select 1 from app.notifications where push_state is null and voided_at is null and created_at > now() - interval '30 minutes')
          or exists (select 1 from app.resident_pushes where push_state is null and created_at > now() - interval '30 minutes'))
$$;

create or replace function app.purge_ephemeral() returns jsonb
language plpgsql set search_path = app, pg_temp as $$
declare a int; b int; c int; d int;
begin
  update app.reports set device_hash = null where device_hash is not null and created_at < now() - interval '24 hours';
  get diagnostics a = row_count;
  delete from app.rate_limits where window_start < now() - interval '2 days';
  get diagnostics b = row_count;
  c := app.purge_sandbox(24);
  delete from app.team_devices where expires_at < now();
  get diagnostics d = row_count;
  return jsonb_build_object('device_hash_cleared', a, 'rate_limits_deleted', b, 'sandbox_deleted', c, 'devices_expired', d);
end $$;

drop index if exists app.notifications_push_sending;
drop index if exists app.resident_pushes_push_sending;
drop function if exists app.cron_health(integer);
do $$
begin
  if exists (select 1 from pg_extension where extname = 'pg_cron') and exists (select 1 from cron.job where jobname = 'dalbit-cron-purge') then
    perform cron.unschedule('dalbit-cron-purge');
  end if;
end $$;
drop function if exists app.purge_cron_history(integer);

delete from app.settings where key = 'purge_sandbox_failed';
create or replace function app.tg_touch() returns trigger
language plpgsql as $$
begin
  new.updated_at := greatest(new.updated_at, now());
  return new;
end $$;
reset lock_timeout;
