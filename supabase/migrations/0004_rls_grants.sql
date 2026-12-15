-- 0004_rls_grants — contracts/schema.sql §8 를 그대로 옮긴 파일(계약 원본은 contracts/schema.sql). 손으로 고치지 않는다.
-- §8 RLS·권한 ----------------------------------------------------------
do $$
declare t text;
begin
  foreach t in array array['settings','areas','zones','stores','permit_restaurants','area_coefficients','profiles',
    'duty_roster','reports','report_events','replies','notifications','team_devices','rate_limits','sandbox_sessions',
    'city_snapshots','collector_state','sdot_sensors','sdot_hourly','signals','actions','ai_calls','ai_cache',
    'data_sources']
  loop
    execute format('alter table app.%I enable row level security', t);
    execute format('revoke all on app.%I from public', t);
    execute format('revoke all on app.%I from anon, authenticated', t);
    execute format('create policy %I on app.%I for all to dalbit_api using (true) with check (true)', 'api_' || t, t);
  end loop;
end $$;
-- anon·authenticated 정책은 만들지 않는다(브라우저가 DB에 직접 닿아도 0건).

grant select, insert, update, delete on all tables in schema app to dalbit_api;
revoke update, delete on app.report_events from dalbit_api;   -- 추가만
revoke update, delete on app.ai_calls      from dalbit_api;   -- 추가만
revoke delete on app.signals from dalbit_api;
grant usage, select on all sequences in schema app to dalbit_api;
grant execute on all functions in schema app to dalbit_api;
grant select on app.v_report_state, app.v_data_coverage, app.v_zone_sensor, app.v_zone_restaurants to dalbit_api;
alter default privileges in schema app revoke all on tables from public;

