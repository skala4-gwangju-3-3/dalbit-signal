-- 0107_sandbox_purge — 익명 체험(샌드박스) 신고를 24시간 뒤 지운다 (감사 L35, 2026-12-21)
-- 원칙: 함수 두 개를 or replace 로 바꾸기만 한다(표·열·예약 작업 변화 없음). 멱등. 되돌리기: supabase/rollback/0107_sandbox_purge_down.sql
--   * 지금까지: 매시 정리(dalbit-purge → app.purge_ephemeral)가 24시간 지난 체험 신고에 archived_at 만 채웠다 → 행과 접수번호(SS2-XXXX) 가 영구히 남는다.
--   * 이제: app.purge_sandbox() 가 24시간 지난 is_sandbox 신고와 딸린 행(세션·알림·회신·푸시·기록)을 지운다. 실제 신고는 건드리지 않는다.
--   * report_events 는 추가만 되는 표(트리거)다. 이 함수 안에서만(트랜잭션 한정 플래그 app.purging_sandbox=on),
--     그리고 체험 신고의 기록만 지울 수 있게 트리거에 예외를 둔다. 실제 신고의 기록은 플래그와 무관하게 계속 막힌다.
--   * 예약 작업은 그대로다(dalbit-purge 매시 17분). 적용 즉시 쌓인 옛 체험 신고가 다음 정시 실행에서 한 번에 지워진다.

create or replace function app.tg_forbid_change() returns trigger
language plpgsql as $$
begin
  if tg_op = 'DELETE' and tg_table_name = 'report_events'
     and coalesce(current_setting('app.purging_sandbox', true), '') = 'on'
     and exists (select 1 from app.reports r where r.id = old.report_id and r.is_sandbox) then
    return old;  -- purge_sandbox() 가 체험 신고의 기록을 지우는 경우만
  end if;
  raise exception '% 표는 추가만 할 수 있습니다', tg_table_name using errcode = '42501';
end $$;

create or replace function app.purge_sandbox(p_hours integer default 24) returns integer
language plpgsql set search_path = app, pg_temp as $$
declare ids uuid[]; n integer;
begin
  select coalesce(array_agg(id), '{}') into ids from app.reports
   where is_sandbox and created_at < now() - make_interval(hours => p_hours);
  if cardinality(ids) = 0 then return 0; end if;
  perform set_config('app.purging_sandbox', 'on', true);  -- 이 트랜잭션 안에서만
  delete from app.sandbox_sessions  where report_id = any(ids);
  delete from app.push_subscriptions where report_id = any(ids);
  delete from app.resident_pushes   where report_id = any(ids);
  delete from app.notifications     where report_id = any(ids);
  delete from app.replies           where report_id = any(ids);
  delete from app.report_events     where report_id = any(ids);
  update app.reports set group_id = null where group_id = any(ids);
  delete from app.reports           where id = any(ids);  -- report_contacts·mail_outbox 는 on delete cascade
  get diagnostics n = row_count;
  perform set_config('app.purging_sandbox', 'off', true);
  return n;
end $$;
revoke all on function app.purge_sandbox(integer) from public, dalbit_api;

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
