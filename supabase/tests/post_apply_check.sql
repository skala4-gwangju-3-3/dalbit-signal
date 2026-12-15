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
