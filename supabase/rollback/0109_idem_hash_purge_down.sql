-- 0109 되돌리기: purge_ephemeral 을 0108 판으로 되돌린다(idempotency_key·idem_body_hash 를 더는 지우지 않는다. 체험 삭제 격리·rate_limits 25시간은 0108 그대로 유지).
-- 0108 도 되돌리려면 이 파일을 먼저, 그다음 0108 롤백(0107 판 복귀) 순으로 적용한다.
-- 이미 비운 idempotency_key·idem_body_hash 는 돌아오지 않는다(되돌려도 원문 해시는 복원되지 않는다).
-- 주의: 코드(HMAC 해시)와 함께 되돌려야 한다. 예전 코드는 소금 없는 SHA-256 으로 비교한다.
create or replace function app.purge_ephemeral() returns jsonb
language plpgsql set search_path = app, pg_temp as $$
declare a int; b int; c int; d int;
begin
  perform set_config('app.skip_touch', 'on', true);
  update app.reports set device_hash = null where device_hash is not null and created_at < now() - interval '24 hours';
  get diagnostics a = row_count;
  delete from app.rate_limits where window_start < now() - interval '25 hours';  -- 가장 긴 창(devday)이 86400초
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
  perform set_config('app.skip_touch', 'off', true);
  return jsonb_build_object('device_hash_cleared', a, 'rate_limits_deleted', b, 'sandbox_deleted', c, 'devices_expired', d);
end $$;
