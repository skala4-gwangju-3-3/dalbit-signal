-- 로컬 검사용 스텁(PostGIS·Supabase 없는 PostgreSQL 17). 운영에는 쓰지 않는다.
create role anon nologin;
create role authenticated nologin;
create role service_role nologin;
create schema auth;
create table auth.users (id uuid primary key);
create schema extensions;
-- PostGIS 대체: geometry/geography 를 text 도메인으로, 함수는 같은 이름·같은 인자 수의 가짜
create domain extensions.geometry as text;
create domain extensions.geography as text;
create function extensions.st_setsrid(extensions.geometry, int) returns extensions.geometry language sql immutable as $$ select $1 $$;
create function extensions.st_makepoint(float8, float8) returns extensions.geometry language sql immutable as $$ select format('POINT(%s %s)', $1, $2) $$;
create function extensions.st_multi(extensions.geometry) returns extensions.geometry language sql immutable as $$ select 'MULTI' || $1 $$;
create function extensions.st_geomfromtext(text, int) returns extensions.geometry language sql immutable as $$ select $1 $$;
create function extensions.st_makeenvelope(float8, float8, float8, float8, int) returns extensions.geometry language sql immutable as $$ select format('POLYGON((%s %s,%s %s))', $1, $2, $3, $4) $$;
create function extensions.st_intersection(extensions.geometry, extensions.geometry) returns extensions.geometry language sql immutable as $$ select $2 $$;
create function extensions.st_xmin(extensions.geometry) returns float8 language sql immutable as $$ select 127.05::float8 $$;
create function extensions.st_xmax(extensions.geometry) returns float8 language sql immutable as $$ select 127.06::float8 $$;
create function extensions.st_ymin(extensions.geometry) returns float8 language sql immutable as $$ select 37.53::float8 $$;
create function extensions.st_ymax(extensions.geometry) returns float8 language sql immutable as $$ select 37.54::float8 $$;
create function extensions.st_pointonsurface(extensions.geometry) returns extensions.geometry language sql immutable as $$ select 'POINT(127.055 37.542)'::text $$;
create function extensions.st_distance(extensions.geography, extensions.geography) returns float8 language sql immutable as $$ select 100::float8 $$;
create function extensions.st_dwithin(extensions.geography, extensions.geography, float8) returns boolean language sql immutable as $$ select true $$;
create function extensions.st_contains(extensions.geometry, extensions.geometry) returns boolean language sql immutable as $$ select false $$;
-- pg_cron / pg_net / Vault 대체
create schema cron;
create table cron.job (jobid bigserial primary key, jobname text unique, schedule text, command text);
create function cron.schedule(p_name text, p_schedule text, p_command text) returns bigint language sql as $$
  insert into cron.job (jobname, schedule, command) values (p_name, p_schedule, p_command)
  on conflict (jobname) do update set schedule = excluded.schedule, command = excluded.command returning jobid $$;
create schema net;
create table net.calls (id bigserial primary key, url text, body jsonb, headers jsonb, timeout_ms int);
create function net.http_post(url text, body jsonb default '{}', params jsonb default '{}',
  headers jsonb default '{"Content-Type":"application/json"}', timeout_milliseconds int default 2000) returns bigint
  language sql as $$ insert into net.calls (url, body, headers, timeout_ms) values (url, body, headers, timeout_milliseconds) returning id $$;
create schema vault;
create table vault.secrets_stub (name text primary key, decrypted_secret text);
create view vault.decrypted_secrets as select name, decrypted_secret from vault.secrets_stub;
