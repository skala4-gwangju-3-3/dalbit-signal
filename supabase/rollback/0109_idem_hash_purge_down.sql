-- 0109 되돌리기: purge_ephemeral 을 0107 판으로 되돌린다(idempotency_key·idem_body_hash 를 더는 지우지 않는다).
-- 이미 비운 idempotency_key·idem_body_hash 는 돌아오지 않는다(되돌려도 원문 해시는 복원되지 않는다).
-- 주의: 코드(HMAC 해시)와 함께 되돌려야 한다. 예전 코드는 소금 없는 SHA-256 으로 비교한다.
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
