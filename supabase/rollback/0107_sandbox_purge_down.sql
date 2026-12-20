-- 0107 되돌리기: 체험 신고는 다시 24시간 뒤 보관(archived_at)만 하고, report_events 는 예외 없이 추가만 된다(0003 판).
-- 이미 지워진 체험 신고는 돌아오지 않는다.
create or replace function app.tg_forbid_change() returns trigger
language plpgsql as $$
begin
  raise exception '% 표는 추가만 할 수 있습니다', tg_table_name using errcode = '42501';
end $$;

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

drop function if exists app.purge_sandbox(integer);
