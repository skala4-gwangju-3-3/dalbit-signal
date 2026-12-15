-- 0005_cron — contracts/schema.sql §9 를 그대로 옮긴 파일(계약 원본은 contracts/schema.sql). 손으로 고치지 않는다.
-- §9 예약 작업(pg_cron + pg_net + Vault) --------------------------------
-- 사용자가 먼저 대시보드에서 pg_cron, pg_net 을 켜고 Vault 에 두 비밀을 넣는다(SPEC.md 12절 U-7):
--   select vault.create_secret('https://<배포 주소>', 'dalbit_api_base');
--   select vault.create_secret('<INTERNAL_CRON_SECRET 과 같은 값>', 'dalbit_internal_secret');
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

do $$
begin
  if not exists (select 1 from pg_extension where extname = 'pg_cron') then
    raise notice 'pg_cron 이 꺼져 있다: 예약 작업을 건너뛴다(API 읽기 시점 계산과 Vercel 하루 1회 작업만 남는다)';
    return;
  end if;
  -- UTC 기준. 15:00 KST = 06:00 UTC
  perform cron.schedule('dalbit-deadlines', '* * * * *',  $c$select app.sla_tick()$c$);
  perform cron.schedule('dalbit-purge',     '17 * * * *', $c$select app.purge_ephemeral()$c$);
  if exists (select 1 from pg_extension where extname = 'pg_net') then
    perform cron.schedule('dalbit-collect',     '*/5 * * * *', $c$select app.call_internal('/api/internal/collect', '{}'::jsonb, 25000)$c$);
    perform cron.schedule('dalbit-classify',    '* * * * *',   $c$select app.call_internal('/api/internal/reports/classify-pending', '{}'::jsonb, 20000)$c$);
    perform cron.schedule('dalbit-signal-live', '2-59/10 * * * *', $c$select app.call_internal('/api/internal/signals/recompute', '{"run":"live"}'::jsonb, 30000)$c$);
    perform cron.schedule('dalbit-forecast-15', '0 6 * * *',   $c$select app.call_internal('/api/internal/signals/recompute', '{"run":"daily_15"}'::jsonb, 60000)$c$);
  else
    raise notice 'pg_net 이 꺼져 있다: 수집·분류·신호 호출 작업을 건너뛴다(SPEC.md 6-4 대체 경로)';
  end if;
end $$;

