-- 0단계 적용 확인 쿼리(읽기 전용). 사용: tools/psql_supabase.sh session -f supabase/tests/post_apply_check.sql
select 'tables_app' as check, count(*)::text as value from pg_tables where schemaname='app'
union all select 'tables_without_rls', count(*)::text from pg_tables t join pg_class c on c.relname=t.tablename and c.relnamespace='app'::regnamespace where t.schemaname='app' and not c.relrowsecurity
union all select 'anon_auth_policies', count(*)::text from pg_policies where schemaname='app' and (roles && array['anon','authenticated']::name[] or 'public'=any(roles))
union all select 'functions_app', count(*)::text from pg_proc where pronamespace='app'::regnamespace
union all select 'areas', count(*)::text from app.areas
union all select 'zones', count(*)::text from app.zones
union all select 'stores', count(*)::text from app.stores
union all select 'settings', count(*)::text from app.settings
union all select 'data_sources', count(*)::text from app.data_sources
union all select 'cron_jobs', count(*)::text from cron.job
union all select 'ext_'||extname, extversion from pg_extension where extname in ('postgis','pg_cron','pg_net','pgcrypto')
order by 1;
select a.id, a.poi_code, a.citydata_area_nm, round(extensions.st_x(a.center)::numeric,6) as lon, round(extensions.st_y(a.center)::numeric,6) as lat, a.geom_source from app.areas a order by a.id;
select jobname, schedule, active from cron.job order by jobname;
-- 0102b·0103·0105 적용 확인(읽기 전용). 기대: zones_v2b_backup 20(0102b 적용) 또는 0(0102a/미적용), weather_multiplier_check 에 0.9, precip 0.9(운영자가 바꾼 값이면 그 값)
select 'zones_before_0102b' as check, case when to_regclass('app.zones_before_0102b') is null then 'none' else (select count(*)::text from app.zones_before_0102b) end as value
union all select 'weather_multiplier_check', pg_get_constraintdef(oid) from pg_constraint where conrelid = 'app.signals'::regclass and contype = 'c' and pg_get_constraintdef(oid) like '%weather_multiplier%'
union all select 'settings_signal_weather_precip', value #>> '{weather,precip}' from app.settings where key = 'signal';
-- 0108·0109 순서 확인(읽기 전용). 기대: true. false 면 0109 뒤에 0108 만 다시 적용했거나 0108 롤백만 적용한 것 → 0109 를 다시 적용한다(재전송 해시 24시간 정리 idem_cleared 가 빠진다)
select 'purge_ephemeral_has_idem_cleared' as check, coalesce(pg_get_functiondef(to_regprocedure('app.purge_ephemeral()')) like '%idem_cleared%', false)::text as value;
