-- 0109_idem_hash_purge — 재전송 판별용 본문 해시(idem_body_hash)와 Idempotency-Key 를 24시간 뒤 지운다 (Fable D-04, 2026-12-21)
-- 원칙: 표·열 변화 없음. 함수 하나를 or replace 로 바꾸고 기존 행의 값을 한 번 비운다. 멱등. 되돌리기: supabase/rollback/0109_idem_hash_purge_down.sql
--   * 지금까지: idem_body_hash 가 '가리기 전 원문'의 소금 없는 SHA-256 이고 영구히 남았다 → DB 를 읽는 사람이 QR 토큰·언어를 알면
--     전화번호 숫자를 대입해 가려진 번호를 되찾을 수 있다('원문 미저장' 안내와 어긋남).
--   * 이제: API 는 가린 글 + 서버 비밀 HMAC 으로만 해시를 만든다(새 환경 변수 없음, 기존 DEVICE_HASH_SECRET). 그리고
--     app.purge_ephemeral() 이 24시간 지난 행의 idempotency_key·idem_body_hash 를 비운다(재전송 판별은 몇 분이면 충분).
--   * 이미 쌓인 값은 예전 방식(소금 없는 SHA-256)이라 지금 바로 비운다. 비우면 그 신고의 같은 키 재전송은 새 접수로 처리되지만,
--     배포 시점에 응답을 못 받고 다시 보내는 드문 경우뿐이다(새 해시와는 어차피 달라 409 가 되므로 비우는 쪽이 낫다).
--   * 예약 작업은 그대로다(dalbit-purge 매시 17분).
--   * 0108(ops)도 같은 함수를 다시 정의했다(체험 삭제 예외 격리·실패 표시, rate_limits 25시간, updated_at 보존). 번호순(0108 → 0109)으로 적용하면
--     번호가 뒤인 이 파일이 나중에 적용되므로 0108 의 변경을 모두 포함한 판이 남는다. 이 파일은 0108 이 먼저 적용돼 있어야 한다(app.tg_touch 의 건너뜀 스위치를 쓴다).
--     번호순을 지킬 때만 약속한다: 이 파일 뒤에 0108 만 다시 적용하거나 0108 롤백만 적용하면 purge_ephemeral 이 0108 판(또는 0107 판)이 되어
--     재전송 해시 24시간 정리(idem_cleared)가 오류 없이 빠진다. 그럴 때는 이 파일을 다시 적용한다. 0109 롤백은 0108 판으로 되돌린다.
--   * 일괄 비우기와 24시간 정리 UPDATE 는 reports.updated_at 을 올리지 않는다(직원 증분 목록이 전부 다시 내려오지 않게. app.skip_touch).

do $$
begin
  perform set_config('app.skip_touch', 'on', true);  -- 트랜잭션 로컬
  update app.reports set idempotency_key = null, idem_body_hash = null
   where idem_body_hash is not null or idempotency_key is not null;
  perform set_config('app.skip_touch', 'off', true);  -- 블록이 끝나면 끈다(이 파일 뒤나 같은 트랜잭션의 보통 UPDATE 는 updated_at 을 올린다)
end $$;

create or replace function app.purge_ephemeral() returns jsonb
language plpgsql set search_path = app, pg_temp as $$
declare a int; b int; c int; d int; e int;
begin
  perform set_config('app.skip_touch', 'on', true);  -- 0108 과 같다: 정리 UPDATE 는 updated_at 을 올리지 않는다(함수 끝에서 해제)
  update app.reports set device_hash = null where device_hash is not null and created_at < now() - interval '24 hours';
  get diagnostics a = row_count;
  delete from app.rate_limits where window_start < now() - interval '25 hours';  -- 가장 긴 창(devday)이 86400초 (0108 과 같다)
  get diagnostics b = row_count;
  begin
    c := app.purge_sandbox(24);
    delete from app.settings where key = 'purge_sandbox_failed';
  exception when others then  -- 0108 과 같다: 이 블록의 변경만 되돌리고 앞뒤 정리는 유지. 값 -1 + 실패 표시(헬스 purge_failed)
    raise warning 'purge_sandbox 실패(%): %', sqlstate, sqlerrm;
    c := -1;
    begin  -- 표시를 못 남겨도 나머지 정리는 끝나야 한다
      insert into app.settings (key, value, note) values ('purge_sandbox_failed', jsonb_build_object('at', now()), '체험 신고 삭제 실패 표시. app.cron_health 가 읽고 다음 성공 때 지운다')
      on conflict (key) do update set value = excluded.value, updated_at = now();
    exception when others then
      raise warning 'purge_sandbox 실패 표시 못 남김(%): %', sqlstate, sqlerrm;
    end;
  end;
  delete from app.team_devices where expires_at < now();
  get diagnostics d = row_count;
  update app.reports set idempotency_key = null, idem_body_hash = null
   where (idempotency_key is not null or idem_body_hash is not null) and created_at < now() - interval '24 hours';
  get diagnostics e = row_count;
  perform set_config('app.skip_touch', 'off', true);
  return jsonb_build_object('device_hash_cleared', a, 'rate_limits_deleted', b, 'sandbox_deleted', c, 'devices_expired', d, 'idem_cleared', e);
end $$;
