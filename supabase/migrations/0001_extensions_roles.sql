-- 0001_extensions_roles — contracts/schema.sql §0~§1 를 그대로 옮긴 파일(계약 원본은 contracts/schema.sql). 손으로 고치지 않는다.
-- P2: pg_cron·pg_net 켬(SPEC 0-2). 대시보드 대신 SQL로.
create extension if not exists pg_cron;
create extension if not exists pg_net with schema extensions;
-- §0 확장 ---------------------------------------------------------------
-- Supabase 는 확장을 extensions 스키마에 둔다. PostGIS 가 안 켜지면 여기서 멈춘다.
create schema if not exists extensions;
create extension if not exists pgcrypto with schema extensions;
create extension if not exists postgis  with schema extensions;
-- pg_cron, pg_net 은 대시보드 Integrations 에서 켠 뒤 §9 를 올린다.

-- §1 스키마와 역할 ------------------------------------------------------
create schema if not exists app;
revoke all on schema app from public;

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'dalbit_api') then
    -- 로그인 역할이 아니다(비밀번호 없음). postgres 가 `set local role dalbit_api` 로만 쓴다(P1, SPEC 0-2).
    create role dalbit_api nologin noinherit;
  end if;
end $$;

grant usage on schema app to dalbit_api;
grant usage on schema extensions to dalbit_api;
-- PG16+: 역할을 만든 사람은 ADMIN 만 받고 SET 권한은 없다. SET 만 준다(INHERIT 는 주지 않는다 → postgres 가
-- 자동으로 dalbit_api 권한을 쓰지 않음). 2026-12-16 Supabase PG 17.12 에서 rollback 시험으로 확인.
grant dalbit_api to postgres with inherit false, set true;
