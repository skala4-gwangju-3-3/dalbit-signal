-- 0109_idem_hash_purge — 재전송 판별용 본문 해시(idem_body_hash)와 Idempotency-Key 를 24시간 뒤 지운다 (Fable D-04, 2026-12-21)
-- 원칙: 표·열 변화 없음. 함수 하나를 or replace 로 바꾸고 기존 행의 값을 한 번 비운다. 멱등. 되돌리기: supabase/rollback/0109_idem_hash_purge_down.sql
--   * 지금까지: idem_body_hash 가 '가리기 전 원문'의 소금 없는 SHA-256 이고 영구히 남았다 → DB 를 읽는 사람이 QR 토큰·언어를 알면
--     전화번호 숫자를 대입해 가려진 번호를 되찾을 수 있다('원문 미저장' 안내와 어긋남).
--   * 이제: API 는 가린 글 + 서버 비밀 HMAC 으로만 해시를 만든다(새 환경 변수 없음, 기존 DEVICE_HASH_SECRET). 그리고
--     app.purge_ephemeral() 이 24시간 지난 행의 idempotency_key·idem_body_hash 를 비운다(재전송 판별은 몇 분이면 충분).
--   * 이미 쌓인 값은 예전 방식(소금 없는 SHA-256)이라 지금 바로 비운다. 비우면 그 신고의 같은 키 재전송은 새 접수로 처리되지만,
--     배포 시점에 응답을 못 받고 다시 보내는 드문 경우뿐이다(새 해시와는 어차피 달라 409 가 되므로 비우는 쪽이 낫다).
--   * 예약 작업은 그대로다(dalbit-purge 매시 17분).
--   * 0108(ops)도 같은 함수를 다시 정의했다(체험 삭제 예외 격리, rate_limits 25시간). 번호가 뒤인 이 파일이 나중에 적용되므로
--     0108 의 변경을 모두 포함한다. 두 파일을 어느 순서로 몇 번 적용해도 마지막에 이 파일 판이 남는다.
--     (0108 만 적용된 DB 에서는 idem_cleared 가 없다. 0109 롤백은 0108 판으로 되돌린다.)

update app.reports set idempotency_key = null, idem_body_hash = null
 where idem_body_hash is not null or idempotency_key is not null;

create or replace function app.purge_ephemeral() returns jsonb
language plpgsql set search_path = app, pg_temp as $$
declare a int; b int; c int; d int; e int;
begin
  update app.reports set device_hash = null where device_hash is not null and created_at < now() - interval '24 hours';
  get diagnostics a = row_count;
  delete from app.rate_limits where window_start < now() - interval '25 hours';  -- 가장 긴 창(devday)이 86400초 (0108 과 같다)
  get diagnostics b = row_count;
  begin
    c := app.purge_sandbox(24);
  exception when others then  -- 0108 과 같다: 이 블록의 변경만 되돌리고 앞뒤 정리는 유지. 값 -1 로 표시
    raise warning 'purge_sandbox 실패(%): %', sqlstate, sqlerrm;
    c := -1;
  end;
  delete from app.team_devices where expires_at < now();
  get diagnostics d = row_count;
  update app.reports set idempotency_key = null, idem_body_hash = null
   where (idempotency_key is not null or idem_body_hash is not null) and created_at < now() - interval '24 hours';
  get diagnostics e = row_count;
  return jsonb_build_object('device_hash_cleared', a, 'rate_limits_deleted', b, 'sandbox_deleted', c, 'devices_expired', d, 'idem_cleared', e);
end $$;
