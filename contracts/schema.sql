-- =====================================================================
-- 달빛신호등 schema.sql  (rc1, 2026-12-16)
-- 대상: Supabase PostgreSQL 17 + PostGIS 3 (서울 ap-northeast-2)
-- 구현 위치: dalbit-app/supabase/migrations/ 로 아래 구획(§)마다 파일을 나눈다.
--   0001_extensions_roles.sql  §0~§1
--   0002_types_tables.sql      §2~§5
--   0003_functions_triggers.sql §6~§7
--   0004_rls_grants.sql        §8
--   0005_cron.sql              §9   (pg_cron·pg_net·Vault가 켜진 뒤)
--   0090_seed.sql              §10  (시드. 운영·연습 공통)
-- 원칙
--   * 모든 업무 표는 app 스키마(Data API에 노출하지 않는다) + RLS 켬 + anon·authenticated 정책 없음.
--   * FastAPI는 풀러 6543(트랜잭션 모드, prepare_threshold=None)에 postgres.<ref> 로 접속하고,
--     트랜잭션마다 `set local role dalbit_api` 로 권한을 내린다(P1 리드 결정: dalbit_api 는 로그인 역할이 아니다.
--     비밀번호·풀러 사용자 정의 역할이 필요 없다. 권한 검사는 dalbit_api 기준으로 그대로 동작한다).
--   * 신고 원문 열, 내 신고 토큰 열은 없다. IP 원본은 저장하지 않는다(해시만, 24시간).
--   * report_events 는 추가만, signals(daily_15) 는 덮어쓰기 금지 — 트리거로 막는다.
--   * 시각은 timestamptz. 한국 시각 판단은 'Asia/Seoul' 로 바꿔서 한다. pg_cron 은 UTC 기준이다.
-- 되돌리기: 개발 중에는 `drop schema app cascade;` 뒤 다시 올린다(운영 DB에서는 금지, SPEC.md 4-7).
-- =====================================================================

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

-- §2 값 종류 -----------------------------------------------------------
create type app.category      as enum ('noise','trash','passage','smoking','outdoor_area','safety','other');
create type app.urgency       as enum ('urgent','normal','low');
create type app.report_status as enum ('received','assigned','acked','resolved','replied','escalated','hidden');
create type app.staff_role    as enum ('merchant','duty','ops','gu');
create type app.ai_source     as enum ('ai','cache','rule','human');
create type app.signal_level  as enum ('green','yellow','red');
create type app.signal_run    as enum ('daily_15','live');
create type app.adjacency     as enum ('adjacent','one_block','apart');
create type app.resolve_code  as enum ('warned','cleaned','not_applicable','cannot_handle');
create type app.hide_reason   as enum ('spam','abuse','duplicate','test');

-- §3 기준 표 ------------------------------------------------------------
create table app.settings (
  key        text primary key,
  value      jsonb not null,
  note       text,
  updated_at timestamptz not null default now(),
  updated_by text
);
comment on table app.settings is '기한·한도·기능 스위치. 바꾸면 API가 60초 안에 다시 읽는다';

create table app.areas (
  id               text primary key check (id ~ '^[a-z][a-z0-9-]{1,30}$'),
  name             text not null,
  poi_code         text not null unique check (poi_code ~ '^POI[0-9]{3}$'),
  citydata_area_nm text not null unique,           -- API 호출에 쓰는 장소명
  code_prefix      text not null unique check (code_prefix ~ '^[A-Z]{2}$'),
  kind             text not null,                  -- 발달상권, 인구밀집지역
  admin_dong_codes text[] not null default '{}',
  center           extensions.geometry(Point, 4326) not null,
  geom             extensions.geometry(MultiPolygon, 4326),
  geom_source      text not null,                  -- 'OA-21285 영역 파일' 또는 'bbox_placeholder'
  is_demo_primary  boolean not null default false,
  created_at       timestamptz not null default now()
);
create index areas_geom_gix on app.areas using gist (geom);

create table app.zones (
  id                    text primary key check (id ~ '^(SS|KD|SD|GR|CD)-[1-9]$'),
  area_id               text not null references app.areas(id),
  zone_no               smallint not null check (zone_no between 1 and 9),
  name                  text not null,
  geom                  extensions.geometry(MultiPolygon, 4326),
  is_provisional        boolean not null default true,  -- 손으로 그린 경계가 오기 전 2x2 분할 구역
  residential_adjacency app.adjacency not null default 'one_block',
  adjacency_note        text,                            -- 판단 근거 한 줄
  qr_token              text not null unique
                        default translate(encode(extensions.gen_random_bytes(12), 'base64'), '+/', '-_')
                        check (qr_token ~ '^[A-Za-z0-9_-]{8,32}$'),
  qr_rotated_at         timestamptz,
  accepting             boolean not null default true,
  unique (area_id, zone_no)
);
create index zones_geom_gix on app.zones using gist (geom);

create table app.stores (
  id            uuid primary key default gen_random_uuid(),
  zone_id       text not null references app.zones(id),
  display_name  text not null,                      -- 가상 상호(시연 가게 n)
  category      text not null,                      -- 인허가 업태(UPTAENM)
  geom          extensions.geometry(Point, 4326) not null,
  is_synthetic  boolean not null default true,      -- 상호가 가상이면 true
  permit_source jsonb not null default '{}',        -- {"dataset":"OA-18655","mgtno":"3030000-101-..."} 상호·전화는 넣지 않는다
  tm_x          numeric(12,3),                      -- EPSG:5174 원값(검증용)
  tm_y          numeric(12,3),
  active        boolean not null default true,
  created_at    timestamptz not null default now()
);
create index stores_geom_gix on app.stores using gist (geom);
create index stores_zone_idx on app.stores (zone_id) where active;

-- 영업 중 일반음식점(구역별 개수용). 상호·전화번호는 적재하지 않는다.
create table app.permit_restaurants (
  mgtno      text primary key,
  gu         text not null check (gu in ('성동구','광진구','동작구','관악구','서초구','강남구','도봉구','노원구')),
  uptae      text,
  geom       extensions.geometry(Point, 4326) not null,
  tm_x       numeric(12,3) not null,
  tm_y       numeric(12,3) not null,
  source     text not null,                       -- 'LOCALDATA_072404_SD_20261216' 등
  loaded_at  timestamptz not null default now()
);
create index permit_restaurants_gix on app.permit_restaurants using gist (geom);

create table app.area_coefficients (
  area_id           text primary key references app.areas(id),
  residential_ratio numeric(4,3) check (residential_ratio between 0 and 1.5),
  basis             jsonb not null default '{}',   -- {"dong":"화양동","h04":28752,"h23":36193,"days":"금·토","month":"2026-11"}
  computed_at       timestamptz not null default now()
);

-- §4 사람과 신고 --------------------------------------------------------
create table app.profiles (
  user_id      uuid primary key references auth.users(id) on delete cascade,
  role         app.staff_role not null,
  store_id     uuid references app.stores(id),
  display_name text not null,
  area_ids     text[] not null default '{seongsu-cafe,kondae,sadang,garosu,changdong}',  -- 0092(P8)에서 5곳
  active       boolean not null default true,
  created_at   timestamptz not null default now(),
  check (role <> 'merchant' or store_id is not null)
);

create table app.duty_roster (
  id             bigint generated always as identity primary key,
  area_id        text not null references app.areas(id),
  starts_at      timestamptz not null,
  ends_at        timestamptz not null,
  user_id        uuid not null references app.profiles(user_id),
  backup_user_id uuid references app.profiles(user_id),
  check (ends_at > starts_at)
);
create index duty_roster_time_idx on app.duty_roster (area_id, starts_at, ends_at);

create table app.reports (
  id               uuid primary key default gen_random_uuid(),
  public_code      text not null unique check (public_code ~ '^(SS|KD|SD|GR|CD)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$'),
  zone_id          text not null references app.zones(id),
  area_id          text not null references app.areas(id),
  lang             text not null default 'ko' check (lang in ('ko','en','zh','ja')),
  text_masked      text not null check (char_length(text_masked) between 1 and 500),  -- 가린 글만. 원문 열은 없다
  summary_ko       text check (char_length(summary_ko) <= 120),
  category         app.category not null,
  urgency          app.urgency not null,
  rule_category    app.category not null,          -- 규칙 분류 결과(비교·평가용)
  rule_urgency     app.urgency not null,
  ai_source        app.ai_source not null default 'rule',
  ai_model         text,
  ai_confidence    numeric(4,3) check (ai_confidence between 0 and 1),
  ai_cat_p         numeric(4,3),
  ai_urg_p         numeric(4,3),
  ai_flags         jsonb not null default '{}',     -- {"manipulation":0.01,"abuse":0.02,"pii":0.7,"spam":0.0}
  ai_attempted_at  timestamptz,                     -- null = 아직 시도 안 함(한 건에 한 번)
  ai_classified_at timestamptz,
  ai_latency_ms    integer,
  needs_review     boolean not null default false,
  review_reasons   text[] not null default '{}',
  is_flagged       boolean not null default false,
  flag_reason      text,
  emergency_notice boolean not null default false,
  status           app.report_status not null default 'received',
  store_ids        uuid[] not null default '{}',
  group_id         uuid references app.reports(id),
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  ack_due_at       timestamptz not null,
  action_due_at    timestamptz not null,
  reply_due_at     timestamptz not null,
  acked_at         timestamptz,
  resolved_at      timestamptz,
  resolve_code     app.resolve_code,
  resolve_memo     text check (char_length(resolve_memo) <= 200),
  replied_at       timestamptz,                     -- 사람이 승인한 첫 회신 시각
  escalated_at     timestamptz,
  hidden_at        timestamptz,
  hide_reason      app.hide_reason,
  device_hash      bytea,                           -- HMAC(기기 쿠키). 24시간 뒤 null
  idempotency_key  uuid unique,
  idem_body_hash   bytea,                           -- 같은 키 + 다른 본문이면 409
  demo_shift_min   integer not null default 0 check (demo_shift_min >= 0),
  is_demo_case     boolean not null default false,
  is_test          boolean not null default false,
  is_synthetic     boolean not null default false,
  is_sandbox       boolean not null default false,
  archived_at      timestamptz,
  feedback_score   smallint check (feedback_score between 1 and 5),
  feedback_at      timestamptz,
  version          integer not null default 1,
  check (demo_shift_min = 0 or is_demo_case),
  check (not (is_synthetic and is_demo_case))
);
comment on table app.reports is '신고 원문은 저장하지 않는다. text_masked 는 정규식 가림을 거친 글이다';
create index reports_live_idx     on app.reports (status, created_at desc) where archived_at is null and not is_sandbox;
create index reports_updated_idx  on app.reports (updated_at desc) where archived_at is null;
create index reports_zone_idx     on app.reports (zone_id, category, created_at desc);
create index reports_pending_ai   on app.reports (created_at) where ai_attempted_at is null;
create index reports_store_ids    on app.reports using gin (store_ids);
create index reports_group_idx    on app.reports (group_id) where group_id is not null;
create index reports_device_idx   on app.reports (created_at) where device_hash is not null;

create table app.report_events (
  id         bigint generated always as identity primary key,
  report_id  uuid not null references app.reports(id),
  type       text not null check (type in (
               'received','rule_classified','ai_classified','ai_failed','assigned','notified','acked','resolved',
               'undone','reassigned','masked','draft_created','replied','progress_replied','escalated',
               'auto_escalated','hidden','grouped','demo_aged','demo_reverted','feedback','archived')),
  actor_role text not null check (actor_role in ('system','resident','merchant','duty','ops','gu')),
  actor_id   uuid,
  detail     jsonb not null default '{}',          -- 개인정보·본문을 넣지 않는다
  created_at timestamptz not null default now()
);
create index report_events_report_idx on app.report_events (report_id, id);

create table app.replies (
  id               uuid primary key default gen_random_uuid(),
  report_id        uuid not null references app.reports(id),
  lang             text not null default 'ko' check (lang in ('ko','en','zh','ja')),
  draft_text       text check (char_length(draft_text) <= 600),
  draft_text_ko    text check (char_length(draft_text_ko) <= 600),
  draft_source     text check (draft_source in ('luna','template')),
  draft_created_at timestamptz,
  draft_created_by uuid,
  approved_text    text check (char_length(approved_text) <= 600),
  approved_text_ko text check (char_length(approved_text_ko) <= 600),
  approved_kind    text check (approved_kind in ('final','progress')),
  approved_by      uuid,
  approved_at      timestamptz,
  check ((approved_text is null) = (approved_at is null))
);
create index replies_report_idx on app.replies (report_id, approved_at);

create table app.notifications (
  id              bigint generated always as identity primary key,
  report_id       uuid references app.reports(id),
  kind            text not null check (kind in ('new_report','ack_overdue','action_overdue','reply_due_4h',
                                                 'reply_due_1h','escalated','zone_alert','review_needed')),
  target_role     text check (target_role in ('merchant','duty','ops','gu')),
  target_store_id uuid references app.stores(id),
  target_user_id  uuid,
  created_at      timestamptz not null default now(),
  read_at         timestamptz,
  voided_at       timestamptz,
  check (target_role is not null or target_store_id is not null or target_user_id is not null)
);
-- 같은 신고·같은 종류·같은 대상에게는 한 번만(무효 처리된 것은 빼고 센다)
create unique index notifications_dedupe on app.notifications
  (report_id, kind, coalesce(target_role, ''), coalesce(target_store_id, '00000000-0000-0000-0000-000000000000'::uuid),
   coalesce(target_user_id, '00000000-0000-0000-0000-000000000000'::uuid))
  where voided_at is null;
create index notifications_target_idx on app.notifications (created_at desc) where voided_at is null;

create table app.team_devices (
  device_hash bytea primary key,
  label       text not null check (char_length(label) <= 30),
  created_by  uuid,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null
);

create table app.rate_limits (
  key          text not null,                    -- 'dev:<hash>', 'ip:<hash>', 'login:<hash>', 'zone:<id>'
  window_start timestamptz not null,
  window_s     integer not null,
  count        integer not null default 0,
  primary key (key, window_s, window_start)
);

create table app.sandbox_sessions (
  sid        uuid primary key default gen_random_uuid(),
  report_id  uuid not null references app.reports(id),
  token_hash bytea not null,
  step       text not null default 'reported' check (step in ('reported','acked','resolved','drafted','replied')),
  expires_at timestamptz not null,
  created_at timestamptz not null default now()
);

-- §5 자료·신호·AI ------------------------------------------------------
create table app.city_snapshots (
  id          bigint generated always as identity primary key,
  area_id     text not null references app.areas(id),
  kind        text not null check (kind in ('ppltn','citydata')),
  fetched_at  timestamptz not null,               -- 우리가 받은 시각
  data_time   timestamptz not null,               -- PPLTN_TIME(서울시 자료 기준 시각, KST)
  congest_lvl text not null check (congest_lvl in ('여유','보통','약간 붐빔','붐빔')),
  ppltn_min   integer,
  ppltn_max   integer,
  resnt_rate  numeric(5,2),
  fcst        jsonb not null default '[]',        -- [{"t":"2026-12-16T02:00+09:00","lvl":"여유","min":7000,"max":7500}] 12개
  weather     jsonb,                              -- citydata만: {"time","temp","precpt_type","pcp_msg","fcst24":[{"dt","temp","rain_chance","precpt_type","sky"}]}
  source      text not null check (source in ('server','laptop_archive','replay')),
  unique (area_id, kind, data_time)
);
create index city_snapshots_recent on app.city_snapshots (area_id, kind, fetched_at desc);
comment on table app.city_snapshots is '응답 전체(통합 1건 약 180KB)는 저장하지 않는다. 뽑은 값만';

create table app.collector_state (
  source          text not null check (source in ('ppltn','citydata','sdot','kma')),
  area_id         text not null default '-',
  last_fetched_at timestamptz,
  last_data_time  timestamptz,
  fail_streak     integer not null default 0,
  last_error_code text,
  primary key (source, area_id)
);

-- 기상청 단기예보(getVilageFcst) 뽑은 값. 신호 계산이 서울시 실시간 날씨가 없거나 오래됐을 때 대체로 쓴다(S4)
create table if not exists app.weather_forecasts (
  id         bigint generated always as identity primary key,
  fetched_at timestamptz not null default now(),
  base_time  timestamptz not null,                 -- 기상청 발표 시각(02·05·08·11·14·17·20·23시 KST)
  nx         integer not null,
  ny         integer not null,
  rows       jsonb not null default '[]',          -- [{"dt":"2026-12-16T21:00+09:00","temp":3.0,"pop":20,"pty":0,"sky":1}] 시각별
  source     text not null default 'server' check (source in ('server','replay')),
  unique (nx, ny, base_time)
);
create index if not exists weather_forecasts_recent on app.weather_forecasts (base_time desc, fetched_at desc);
comment on table app.weather_forecasts is '기상청 단기예보(getVilageFcst) 뽑은 값. 신호 계산이 서울시 실시간 날씨가 없거나 오래됐을 때 대체로 쓴다(S4)';

create table app.sdot_sensors (
  id              text primary key,                -- 모델 시리얼(V02Q1940744 등)
  address         text,
  geom            extensions.geometry(Point, 4326) not null,
  excluded        boolean not null default false,
  excluded_reason text check (excluded_reason in ('flat_values','too_many_missing','no_recent_data')),
  stats           jsonb not null default '{}',     -- {"std_7d":0.1,"missing_rate_7d":0.02,"last_seen":"..."}
  evaluated_at    timestamptz
);
create index sdot_sensors_gix on app.sdot_sensors using gist (geom);

create table app.sdot_hourly (
  sensor_id text not null references app.sdot_sensors(id),
  hour_ts   timestamptz not null,
  noise_avg numeric(5,2),
  noise_max numeric(5,2),
  noise_min numeric(5,2),
  source    text not null check (source in ('api','weekly_file')),
  primary key (sensor_id, hour_ts)
);

create table app.signals (
  id                 bigint generated always as identity primary key,
  area_id            text not null references app.areas(id),
  zone_id            text not null references app.zones(id),
  target_date        date not null,                -- 그 밤의 날짜(KST). 00~05시는 전날 밤에 속한다
  hour               smallint not null check (hour between 0 and 23),
  run                app.signal_run not null,
  level              app.signal_level not null,
  score              numeric(5,1) not null check (score between 0 and 100),
  components         jsonb not null,               -- 축별 score·weight·input
  weather_multiplier numeric(2,1) not null check (weather_multiplier in (0.3, 0.5, 0.8, 1.0)),
  reason             text not null check (char_length(reason) <= 160),
  rule_version       text not null,
  forecast_basis     text not null check (forecast_basis in ('forecast','typical_weekday','typical_all','none')),
  typical_days       integer,
  noise_basis        text not null check (noise_basis in ('live','weekly_file','none')),
  sensors_used       jsonb not null default '[]',
  sensors_excluded   integer not null default 0,
  fetched_at         timestamptz,
  data_time          timestamptz,
  computed_at        timestamptz not null default now(),
  unique (zone_id, target_date, hour, run)
);
create index signals_lookup on app.signals (area_id, target_date, run);

create table app.actions (
  id          uuid primary key default gen_random_uuid(),
  signal_id   bigint not null references app.signals(id),
  store_id    uuid not null references app.stores(id),
  zone_id     text not null references app.zones(id),
  target_date date not null,
  hour        smallint not null,
  level       app.signal_level not null,
  text        text not null check (char_length(text) <= 60),
  due_time    time not null,
  done_at     timestamptz,
  done_by     uuid,
  created_at  timestamptz not null default now(),
  unique (store_id, signal_id, text)
);

create table app.ai_calls (
  id          bigint generated always as identity primary key,
  purpose     text not null check (purpose in ('classify','draft','summary','recheck','narrative','eval','probe')),
  provider    text not null check (provider in ('jev','openai')),
  model       text not null,
  env         text not null check (env in ('dev','eval','ci','staging','prod')),
  report_id   uuid,
  tokens_in   integer not null default 0,
  tokens_out  integer not null default 0,
  cost_usd    numeric(12,8) not null default 0,
  latency_ms  integer,
  ok          boolean not null,
  error_code  text,                                -- timeout, http_429, http_5xx, schema, validator, budget
  cache_hit   boolean not null default false,
  created_at  timestamptz not null default now()
);
comment on table app.ai_calls is '비용·지연 집계용. 요청·응답 본문을 남기지 않는다';
create index ai_calls_env_time on app.ai_calls (env, created_at);

create table app.ai_cache (
  key            bytea primary key,               -- sha256(purpose|model|prompt_version|정규화한 가린 글)
  purpose        text not null,
  model          text not null,
  prompt_version text not null,
  result         jsonb not null,
  hits           integer not null default 0,
  created_at     timestamptz not null default now(),
  last_hit_at    timestamptz
);

create table app.data_sources (
  id          text primary key,
  name        text not null,
  provider    text not null,
  dataset_id  text,
  url         text,
  use         text not null,
  kind        text not null check (kind in ('realtime_collected','file','api_on_demand','generated','external_service')),
  period_from timestamptz,                         -- 파일 자료의 기간(실시간 자료는 city_snapshots 에서 계산)
  period_to   timestamptz,
  rows        integer,
  attribution text,
  sort_order  integer not null default 100
);

-- §6 함수 -------------------------------------------------------------
create or replace function app.setting(p_key text) returns jsonb
language sql stable set search_path = app, pg_temp as $$
  select value from app.settings where key = p_key
$$;

-- 기한 계산(단일 출처). 밤 쉬는 시간이 켜져 있고 접수가 그 안이면 열람·조치 기한은 끝 시각(09:00 KST)부터 센다.
-- 회신 기한은 언제나 접수 + reply_min. 긴급도 low 는 normal 과 같다.
create or replace function app.due_times(p_created timestamptz, p_urgency app.urgency,
  out ack_due timestamptz, out action_due timestamptz, out reply_due timestamptz)
language plpgsql stable set search_path = app, pg_temp as $$
declare
  s      jsonb := app.setting('sla');
  nr     jsonb := app.setting('night_rule');
  base   timestamptz := p_created;
  loc    timestamp := p_created at time zone 'Asia/Seoul';
  urgent boolean := (p_urgency = 'urgent');
begin
  if coalesce((nr->>'enabled')::boolean, false)
     and loc::time >= (nr->>'start')::time and loc::time < (nr->>'end')::time then
    base := (loc::date + (nr->>'end')::time) at time zone 'Asia/Seoul';
  end if;
  ack_due    := base + make_interval(mins => (s->>(case when urgent then 'ack_urgent_min' else 'ack_min' end))::int);
  action_due := base + make_interval(mins => (s->>(case when urgent then 'action_urgent_min' else 'action_min' end))::int);
  reply_due  := p_created + make_interval(mins => (s->>'reply_min')::int);
end $$;

-- 알림 한 줄(중복이면 0)
create or replace function app.notify(p_report uuid, p_kind text, p_role text, p_store uuid default null,
                                      p_user uuid default null)
returns integer language plpgsql set search_path = app, pg_temp as $$
declare n integer;
begin
  insert into app.notifications (report_id, kind, target_role, target_store_id, target_user_id)
  values (p_report, p_kind, p_role, p_store, p_user)
  on conflict do nothing;
  get diagnostics n = row_count;
  return n;
end $$;

-- 기한 점검(단일 출처). '따질 시각' = p_now + 그 신고의 demo_shift_min. 전체 시계를 옮기는 설정은 없다.
-- cron 이 1분마다 부르고, API 도 목록·상세를 읽기 전에 부른다(스케줄러가 멈춰도 같은 결과).
create or replace function app.sla_tick(p_report_id uuid default null, p_now timestamptz default now())
returns integer language plpgsql set search_path = app, pg_temp as $$
declare
  r   record;
  n   integer := 0;
  eff timestamptz;
begin
  for r in
    select * from app.reports
     where archived_at is null and not is_sandbox
       and status in ('received','assigned','acked','resolved')
       and (p_report_id is null or id = p_report_id)
     for update skip locked
  loop
    eff := p_now + make_interval(mins => r.demo_shift_min);
    if r.acked_at is null and eff > r.ack_due_at then
      n := n + app.notify(r.id, 'ack_overdue', 'duty');
    end if;
    if r.resolved_at is null and eff > r.action_due_at then
      n := n + app.notify(r.id, 'action_overdue', 'ops');
    end if;
    if r.replied_at is null and eff > r.reply_due_at - interval '4 hours' then
      n := n + app.notify(r.id, 'reply_due_4h', 'duty');
    end if;
    if r.replied_at is null and eff > r.reply_due_at - interval '1 hour' then
      n := n + app.notify(r.id, 'reply_due_1h', 'duty');
    end if;
    if r.replied_at is null and eff > r.reply_due_at then
      update app.reports set status = 'escalated', escalated_at = p_now, updated_at = p_now, version = version + 1
       where id = r.id;
      insert into app.report_events (report_id, type, actor_role, detail)
      values (r.id, 'auto_escalated', 'system', jsonb_build_object('demo_shift_min', r.demo_shift_min));
      n := n + 1 + app.notify(r.id, 'escalated', 'gu');
    end if;
  end loop;
  return n;
end $$;

-- 시연 시간 이동(시연 신고 한 건만). 0 이면 되돌리기.
create or replace function app.demo_age(p_report uuid, p_minutes integer, p_actor uuid default null)
returns app.reports language plpgsql set search_path = app, pg_temp as $$
declare r app.reports;
begin
  if not coalesce((app.setting('demo')->>'enabled')::boolean, false) then
    raise exception 'demo_disabled' using errcode = 'P0002';
  end if;
  select * into r from app.reports where id = p_report for update;
  if not found then raise exception 'not_found' using errcode = 'P0002'; end if;
  if not r.is_demo_case then raise exception 'not_demo_case' using errcode = 'P0001'; end if;
  if p_minutes not in (0, 1200, 1441) then raise exception 'bad_minutes' using errcode = '22023'; end if;

  if p_minutes = 0 then
    update app.notifications set voided_at = now()
     where report_id = p_report and voided_at is null
       and kind in ('ack_overdue','action_overdue','reply_due_4h','reply_due_1h','escalated');
    update app.reports
       set demo_shift_min = 0,
           status = case when status = 'escalated' then 'assigned'::app.report_status else status end,
           escalated_at = null, updated_at = now(), version = version + 1
     where id = p_report;
    insert into app.report_events (report_id, type, actor_role, actor_id, detail)
    values (p_report, 'demo_reverted', 'ops', p_actor, '{}');
  else
    update app.reports set demo_shift_min = p_minutes, updated_at = now(), version = version + 1 where id = p_report;
    insert into app.report_events (report_id, type, actor_role, actor_id, detail)
    values (p_report, 'demo_aged', 'ops', p_actor, jsonb_build_object('minutes', p_minutes));
    perform app.sla_tick(p_report);
  end if;
  select * into r from app.reports where id = p_report;
  return r;
end $$;

-- 고정 창 속도 제한. allowed=false 면 retry_after_s 뒤에 다시.
create or replace function app.rl_hit(p_key text, p_window_s integer, p_limit integer,
  out allowed boolean, out remaining integer, out retry_after_s integer)
language plpgsql set search_path = app, pg_temp as $$
declare
  ws timestamptz := to_timestamp(floor(extract(epoch from now()) / p_window_s) * p_window_s);
  c  integer;
begin
  insert into app.rate_limits (key, window_s, window_start, count) values (p_key, p_window_s, ws, 1)
  on conflict (key, window_s, window_start) do update set count = app.rate_limits.count + 1
  returning count into c;
  allowed := c <= p_limit;
  remaining := greatest(p_limit - c, 0);
  retry_after_s := case when allowed then 0
                        else ceil(extract(epoch from (ws + make_interval(secs => p_window_s) - now())))::int end;
end $$;

-- AI 비용 상한. env<>'prod' 는 누적 dev_total_cap_usd(기본 1.00) 하드 스톱.
-- prod 는 하루·전체 상한. 상한을 올리는 것은 사용자 승인 사항(settings.ai_budget 수정 기록이 남는다).
create or replace function app.ai_budget_ok(p_env text, p_est_usd numeric)
returns boolean language plpgsql set search_path = app, pg_temp as $$
declare
  b     jsonb := app.setting('ai_budget');
  spent numeric;
  day0  timestamptz := date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul';
begin
  perform pg_advisory_xact_lock(hashtext('dalbit_ai_budget'));
  if p_env = 'prod' then
    select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env = 'prod' and created_at >= day0;
    if spent + p_est_usd > (b->>'prod_daily_cap_usd')::numeric then return false; end if;
    if (select count(*) from app.ai_calls where env = 'prod' and created_at >= day0)
       >= coalesce((b->>'prod_daily_max_calls')::int, 2000) then return false; end if;
    select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env = 'prod';
    return spent + p_est_usd <= (b->>'prod_total_cap_usd')::numeric;
  end if;
  select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env <> 'prod';
  return spent + p_est_usd <= (b->>'dev_total_cap_usd')::numeric;
end $$;

-- 매시 정리: 기기 해시 24시간, 속도 제한 2일, 체험 1일
create or replace function app.purge_ephemeral() returns jsonb
language plpgsql set search_path = app, pg_temp as $$
declare a int; b int; c int; d int;
begin
  update app.reports set device_hash = null where device_hash is not null and created_at < now() - interval '24 hours';
  get diagnostics a = row_count;
  delete from app.rate_limits where window_start < now() - interval '2 days';
  get diagnostics b = row_count;
  update app.reports set archived_at = now() where is_sandbox and archived_at is null and created_at < now() - interval '1 day';
  get diagnostics c = row_count;
  delete from app.team_devices where expires_at < now();
  get diagnostics d = row_count;
  return jsonb_build_object('device_hash_cleared', a, 'rate_limits_deleted', b, 'sandbox_archived', c, 'devices_expired', d);
end $$;

-- 읽을 때 계산하는 상태(스케줄러가 멈춰도 화면이 맞게)
create or replace view app.v_report_state with (security_invoker = true) as
select r.id,
       r.status,
       now() + make_interval(mins => r.demo_shift_min) as eff_now,
       case when r.status in ('received','assigned','acked','resolved') and r.replied_at is null
                 and now() + make_interval(mins => r.demo_shift_min) > r.reply_due_at
            then 'escalated'::app.report_status else r.status end as effective_status,
       floor(extract(epoch from r.ack_due_at    - (now() + make_interval(mins => r.demo_shift_min))))::int as ack_remaining_s,
       floor(extract(epoch from r.action_due_at - (now() + make_interval(mins => r.demo_shift_min))))::int as action_remaining_s,
       floor(extract(epoch from r.reply_due_at  - (now() + make_interval(mins => r.demo_shift_min))))::int as reply_remaining_s
  from app.reports r;

-- 실시간 자료 수집 기간(/about/data)
create or replace view app.v_data_coverage with (security_invoker = true) as
select kind as source_id, min(fetched_at) as period_from, max(fetched_at) as period_to, count(*) as rows
  from app.city_snapshots group by kind
union all
select 'kma'::text, min(fetched_at), max(fetched_at), count(*)
  from app.weather_forecasts having count(*) > 0;

-- 구역 → 가장 가까운 유효 S-DoT 센서(300m 안)
create or replace view app.v_zone_sensor with (security_invoker = true) as
select z.id as zone_id, s.id as sensor_id,
       round(extensions.st_distance(z.geom::extensions.geography, s.geom::extensions.geography))::int as distance_m
  from app.zones z
  join lateral (
        select s.* from app.sdot_sensors s
         where not s.excluded
           and extensions.st_dwithin(z.geom::extensions.geography, s.geom::extensions.geography, 300)
         order by extensions.st_distance(z.geom::extensions.geography, s.geom::extensions.geography)
         limit 1) s on true;

-- 구역별 영업 중 음식점 수
create or replace view app.v_zone_restaurants with (security_invoker = true) as
select z.id as zone_id, count(p.mgtno)::int as open_restaurants
  from app.zones z
  left join app.permit_restaurants p on extensions.st_contains(z.geom, p.geom)
 group by z.id;

-- §7 트리거 -----------------------------------------------------------
create or replace function app.tg_forbid_change() returns trigger
language plpgsql as $$
begin
  raise exception '% 표는 추가만 할 수 있습니다', tg_table_name using errcode = '42501';
end $$;
create trigger report_events_append_only before update or delete on app.report_events
  for each row execute function app.tg_forbid_change();

create or replace function app.tg_signals_freeze() returns trigger
language plpgsql as $$
begin
  if old.run = 'daily_15' then
    raise exception '15시 고정 예보는 바꿀 수 없습니다' using errcode = '42501';
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger signals_daily_freeze before update or delete on app.signals
  for each row execute function app.tg_signals_freeze();

create or replace function app.tg_touch() returns trigger
language plpgsql as $$
begin
  new.updated_at := greatest(new.updated_at, now());
  return new;
end $$;
create trigger reports_touch before update on app.reports for each row execute function app.tg_touch();

-- 상태 전이 안전망(API 가 먼저 검사하고 409 를 낸다. 이것은 두 번째 그물)
create or replace function app.tg_status_guard() returns trigger
language plpgsql as $$
declare ok boolean;
begin
  if new.status = old.status then return new; end if;
  ok := (old.status, new.status) in (
    ('received','assigned'), ('received','acked'), ('assigned','acked'), ('acked','resolved'),
    ('resolved','replied'), ('escalated','replied'),
    ('acked','assigned'), ('resolved','acked'),                         -- 되돌리기
    ('received','escalated'), ('assigned','escalated'), ('acked','escalated'), ('resolved','escalated'),
    ('received','hidden'), ('assigned','hidden'), ('acked','hidden'), ('resolved','hidden'),
    ('replied','hidden'), ('escalated','hidden'));
  if not ok and old.status = 'escalated' and new.status = 'assigned' and old.is_demo_case then
    ok := true;                                                          -- 시연 되돌리기만
  end if;
  if not ok then
    raise exception '허용되지 않는 상태 전이 % → %', old.status, new.status using errcode = '23514';
  end if;
  return new;
end $$;
create trigger reports_status_guard before update of status on app.reports
  for each row execute function app.tg_status_guard();

-- §8 RLS·권한 ----------------------------------------------------------
do $$
declare t text;
begin
  foreach t in array array['settings','areas','zones','stores','permit_restaurants','area_coefficients','profiles',
    'duty_roster','reports','report_events','replies','notifications','team_devices','rate_limits','sandbox_sessions',
    'city_snapshots','collector_state','sdot_sensors','sdot_hourly','signals','actions','ai_calls','ai_cache',
    'data_sources','weather_forecasts']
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
revoke update, delete on app.weather_forecasts from dalbit_api;   -- 기상청 예보는 넣고 읽기만
grant usage, select on all sequences in schema app to dalbit_api;
grant execute on all functions in schema app to dalbit_api;
grant select on app.v_report_state, app.v_data_coverage, app.v_zone_sensor, app.v_zone_restaurants to dalbit_api;
alter default privileges in schema app revoke all on tables from public;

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

-- §10 시드 -------------------------------------------------------------
insert into app.settings (key, value, note) values
 ('sla',        '{"ack_min":30,"ack_urgent_min":10,"action_min":120,"action_urgent_min":30,"reply_min":1440}', '팀 제안값. 열람·조치·회신'),
 ('night_rule', '{"enabled":false,"start":"01:00","end":"09:00"}', '시연 설정에서는 끈다(08시 투표)'),
 ('rate_limit', '{"profile":"demo","normal":{"device_10m":3,"device_day":10,"ip_10m":60},"demo":{"device_10m":10,"device_day":50,"ip_10m":300},"login_10m":5}', '13-2'),
 ('zone_alert', '{"window_min":10,"threshold":100}', '구역 경보(막지 않고 알림만)'),
 ('grouping',   '{"window_min":30}', '같은 구역·같은 유형 묶기'),
 ('ai',         '{"mode":"mock","jev_model":"jev-1.14.0","luna_model":"gpt-6-luna","jev_timeout_s":1.5,"luna_timeout_s":2.5,"daily_call_cap":2000,"prompt_version":"p1"}', 'mode: live|recorded|mock|fail|off'),
 ('ai_review',  '{"category_p_min":0.8,"urgency_p_min":0.7,"flag_p_min":0.5,"calibrated":false}', '0.8·0.7은 미보정 잠정값(RESULT.md 판단 4)'),
 ('ai_budget',  '{"dev_total_cap_usd":5.00,"prod_daily_cap_usd":0.50,"prod_total_cap_usd":3.00,"prod_daily_max_calls":2000}', 'dev 누적 5달러 하드 스톱(사용자 12/16 04:3x 지시, COMMON.md). prod 하루 0.50달러(COMMON.md, 환경 변수 AI_DAILY_CAP_USD 가 더 작으면 그 값), 전체 3달러(D-6 추천), 하루 2000회'),
 ('signal',     '{"rule_version":"v1","weights":{"population":0.5,"residential":0.3,"noise":0.2},"thresholds":{"yellow":40,"red":70},"congest_score":{"여유":10,"보통":40,"약간 붐빔":70,"붐빔":100},"adjacency":{"adjacent":1.0,"one_block":0.6,"apart":0.2},"late_boost":{"from_hour":23,"factor":1.2},"noise_db":{"low":45,"high":65},"weather":{"precip":0.3,"rain_chance_min":60,"below5":0.5,"below10":0.8},"hours":[18,19,20,21,22,23,0,1,2],"sensor_radius_m":300}', '계획 5-5 그대로'),
 ('sensor_exclusion', '{"std_7d_min_db":0.5,"missing_rate_max":0.3,"stale_hours":3}', '계획 5-6'),
 ('demo',       '{"enabled":true,"banner":"시연 중입니다. 가상 신고 120건(합성데이터)이 섞여 있습니다."}', '대회 뒤 false'),
 ('poll',       '{"reporter_ms":3000,"reporter_slow_ms":15000,"reporter_slow_after_s":600,"staff_ms":3000,"ops_ms":5000,"signal_ms":60000,"scale":1}', 'SPEC.md 3-4'),
 ('features',   '{"actions":true,"compare":true,"i18n":true,"sandbox":false,"photo":false,"web_push":false,"report_narrative":false,"turnstile":false,"what_if":true,"map":true}', '고도화 스위치. SPEC.md 1절')
on conflict (key) do nothing;

-- 상권 2곳. 성수카페거리 경계는 OA-21285 영역 파일(POI068, 점 17개) 그대로.
-- 건대입구역(POI015) 경계는 점 317개라 시드에는 외곽 사각형만 넣고 collector/load_places.py 가 원본으로 바꾼다.
insert into app.areas (id, name, poi_code, citydata_area_nm, code_prefix, kind, admin_dong_codes, center, geom, geom_source, is_demo_primary)
values
 ('seongsu-cafe', '성수카페거리', 'POI068', '성수카페거리', 'SS', '발달상권', '{}',
  extensions.st_setsrid(extensions.st_makepoint(127.055602, 37.542277), 4326),
  extensions.st_multi(extensions.st_geomfromtext('POLYGON((127.049666 37.544424,127.050018 37.545325,127.050630 37.546891,127.064235 37.542757,127.063926 37.542195,127.062989 37.540491,127.062226 37.539186,127.061847 37.539616,127.057426 37.540979,127.057299 37.540718,127.055056 37.539656,127.054502 37.541020,127.053621 37.542064,127.051038 37.542025,127.051568 37.542898,127.049527 37.544033,127.049666 37.544424))', 4326)),
  'OA-21285 서울시 주요 121장소 영역(2026-12-15 받음)', true),
 ('kondae', '건대입구역', 'POI015', '건대입구역', 'KD', '인구밀집지역', '{}',
  extensions.st_setsrid(extensions.st_makepoint(127.067182, 37.540005), 4326),
  extensions.st_multi(extensions.st_makeenvelope(127.062844, 37.536878, 127.074479, 37.544121, 4326)),
  'bbox_placeholder', false)
on conflict (id) do nothing;

-- 임시 구역 8개: 상권 외곽 사각형을 2x2 로 나눠 상권 경계와 겹친 부분. 이름 뒤 '(임시)'는 화면에서만 붙인다(is_provisional).
insert into app.zones (id, area_id, zone_no, name, geom, is_provisional, residential_adjacency, adjacency_note)
select a.code_prefix || '-' || q.no, a.id, q.no, a.name || ' ' || q.no || '구역',
       extensions.st_multi(extensions.st_intersection(
         a.geom,
         extensions.st_makeenvelope(
           case when q.no in (1,3) then extensions.st_xmin(a.geom) else (extensions.st_xmin(a.geom) + extensions.st_xmax(a.geom)) / 2 end,
           case when q.no in (3,4) then extensions.st_ymin(a.geom) else (extensions.st_ymin(a.geom) + extensions.st_ymax(a.geom)) / 2 end,
           case when q.no in (1,3) then (extensions.st_xmin(a.geom) + extensions.st_xmax(a.geom)) / 2 else extensions.st_xmax(a.geom) end,
           case when q.no in (3,4) then (extensions.st_ymin(a.geom) + extensions.st_ymax(a.geom)) / 2 else extensions.st_ymax(a.geom) end,
           4326))),
       true, 'one_block', '임시값. DT 작업에서 지도를 보고 다시 정한다'
  from app.areas a cross join (values (1),(2),(3),(4)) as q(no)
on conflict (id) do nothing;
-- 교차가 여러 조각이면 MultiPolygon 그대로 둔다. 손으로 그린 경계(data/zones.geojson)가 오면 B-04 가 바꾼다.

-- 임시 가게: 구역마다 3곳, id 고정(인허가 시드가 같은 id의 위치·업태만 바꾼다)
insert into app.stores (id, zone_id, display_name, category, geom, is_synthetic, permit_source)
select ('a0000000-0000-4000-8000-0000000000' || lpad(((z.rn - 1) * 3 + s.k)::text, 2, '0'))::uuid,
       z.id, '시연 가게 ' || ((z.rn - 1) * 3 + s.k), '미정',
       extensions.st_pointonsurface(z.geom), true, '{"dataset":"placeholder"}'
  from (select id, geom, row_number() over (order by id) as rn from app.zones) z
  cross join (values (1),(2),(3)) as s(k)
on conflict (id) do nothing;

-- S-DoT 센서(설치 위치 파일에서 확인한 2대. 나머지는 loader)
insert into app.sdot_sensors (id, address, geom) values
 ('V02Q1940744', '서울특별시 성동구 연무장5길 18',    extensions.st_setsrid(extensions.st_makepoint(127.053111792, 37.544751429), 4326)),
 ('OC3CL200012', '서울특별시 광진구 아차산로29길 75', extensions.st_setsrid(extensions.st_makepoint(127.069731265, 37.544001939), 4326))
on conflict (id) do nothing;

-- 주거 계수: 화양동 값은 12/7 분석 결과(4시 28,752 ÷ 23시 36,193). 성수는 loader 가 계산해 채운다.
insert into app.area_coefficients (area_id, residential_ratio, basis) values
 ('kondae', 0.794, '{"dong":"화양동","h04":28752,"h23":36193,"days":"금·토","month":"2026-11","source":"hwayang_population.py"}'),
 ('seongsu-cafe', null, '{"status":"미계산"}')
on conflict (area_id) do nothing;

insert into app.data_sources (id, name, provider, dataset_id, url, use, kind, period_from, period_to, rows, attribution, sort_order) values
 ('ppltn', '서울시 실시간 인구데이터', '서울 열린데이터광장', 'OA-21778', 'https://data.seoul.go.kr/dataList/OA-21778/A/1/datasetView.do', '신호의 인구 축(혼잡도와 12시간 예측)', 'realtime_collected', null, null, null, null, 10),
 ('citydata', '서울시 실시간 도시데이터', '서울 열린데이터광장', 'OA-21285', 'https://data.seoul.go.kr/dataList/OA-21285/A/1/datasetView.do', '날씨(기온·강수·24시간 예보)', 'realtime_collected', null, null, null, null, 20),
 ('sdot', '스마트서울 도시데이터 센서(S-DoT) 환경정보', '서울 열린데이터광장', 'OA-22833', 'https://data.seoul.go.kr/dataList/OA-22833/F/1/datasetView.do', '신호의 소음 축, 값이 멈춘 센서 제외', 'file', '2026-11-02 00:00+09', '2026-12-06 23:00+09', null, null, 30),
 ('living_pop', '[내국인] 행정동별 서울 생활인구(250m)', '서울 열린데이터광장', 'OA-23016', 'https://data.seoul.go.kr/dataList/OA-23016/F/1/datasetView.do', '주거 축 계수(새벽 4시 ÷ 밤 23시)', 'file', '2026-11-01 00:00+09', '2026-11-30 23:00+09', null, '서울특별시·KT, 서울시 통신데이터', 40),
 ('permits', '성동구·광진구 일반음식점 인허가 정보', '서울 열린데이터광장', 'OA-18655, OA-18656', 'https://data.seoul.go.kr/dataList/OA-18655/S/1/datasetView.do', '구역의 영업 중 음식점 수, 시연 가게 위치·업태(상호는 가상)', 'file', '2026-12-16 00:00+09', '2026-12-16 00:00+09', 33633, null, 50),
 ('places', '서울시 주요 121장소 영역', '서울 열린데이터광장', 'OA-21285', 'https://data.seoul.go.kr/dataList/OA-21285/F/1/datasetView.do', '성수카페거리·건대입구역 경계', 'file', '2026-12-15 14:32+09', '2026-12-15 14:32+09', 121, null, 60),
 ('kma', '기상청 단기예보 조회서비스', '공공데이터포털(기상청)', '15084084', 'https://www.data.go.kr/data/15084084/openapi.do', '날씨 대조·대체(S4)', 'realtime_collected', null, null, null, '기상청', 70),
 ('kakao', '카카오맵', '카카오', null, 'https://apis.map.kakao.com/', '운영 화면 지도', 'external_service', null, null, null, null, 80)
on conflict (id) do nothing;

-- §11 운영 상권 5곳(P8, 2026-12-17) — supabase/migrations/0092_more_areas.sql 과 같다. 위 §2~§5 제약·기본값은 이미 5곳 기준으로 고쳐 두었고,
--     아래 drop/add 는 기존 DB에 덧바를 때를 위한 것(멱등).
-- 0092_more_areas — 운영 상권 2곳 → 5곳 (P8, 2026-12-17)
-- 사용자 지시(12/17 09시): "그 성수랑 건대만 있고 다른곳은 왜 안하는지?" / "운영상권은 몇개까지 추가할건데?"
-- 새 3곳: 사당역(POI029, SD) · 가로수길(POI059, GR) · 창동 신경제 중심지(POI079, CD).
-- 원칙
--   * 기존 행(성수·건대 상권·구역 id·qr_token·가게·신고)은 지우거나 바꾸지 않는다. 예외: 운영·당번·구청 계정의 area_ids 를 5곳으로 넓힌다.
--   * 멱등: insert 는 on conflict do nothing, 제약은 drop if exists 뒤 다시 만든다.
--   * 경계는 우선 외곽 사각형(geom_source='bbox_placeholder'). collector/load_places.py 가 OA-21285 원본으로 바꾼다(id·qr_token 유지).
--   * 가상 신고는 넣지 않는다(시연 배너 '가상 신고 120건'과 기획서 숫자를 지키려고).

-- 1. 접두어·구 이름 제약을 5곳으로 넓힌다(기존 값은 모두 그대로 통과).
alter table app.zones drop constraint if exists zones_id_check;
alter table app.zones add constraint zones_id_check check (id ~ '^(SS|KD|SD|GR|CD)-[1-9]$');
alter table app.reports drop constraint if exists reports_public_code_check;
alter table app.reports add constraint reports_public_code_check check (public_code ~ '^(SS|KD|SD|GR|CD)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$');
alter table app.permit_restaurants drop constraint if exists permit_restaurants_gu_check;
alter table app.permit_restaurants add constraint permit_restaurants_gu_check
  check (gu in ('성동구','광진구','동작구','관악구','서초구','강남구','도봉구','노원구'));  -- 사당역은 동작·관악·서초, 창동은 도봉·노원에 걸친다

-- 2. 새 직원 계정의 기본 상권을 5곳으로.
alter table app.profiles alter column area_ids set default '{seongsu-cafe,kondae,sadang,garosu,changdong}';

-- 3. 상권 3곳. 중심점은 OA-21285 영역 다각형의 면적 중심, 경계는 그 다각형의 외곽 사각형(임시).
insert into app.areas (id, name, poi_code, citydata_area_nm, code_prefix, kind, admin_dong_codes, center, geom, geom_source, is_demo_primary)
values
 ('sadang', '사당역', 'POI029', '사당역', 'SD', '인구밀집지역', '{}',
  extensions.st_setsrid(extensions.st_makepoint(126.981264, 37.477930), 4326),
  extensions.st_multi(extensions.st_makeenvelope(126.977907, 37.473551, 126.985543, 37.480759, 4326)),
  'bbox_placeholder', false),
 ('garosu', '가로수길', 'POI059', '가로수길', 'GR', '발달상권', '{}',
  extensions.st_setsrid(extensions.st_makepoint(127.023572, 37.521389), 4326),
  extensions.st_multi(extensions.st_makeenvelope(127.017816, 37.516112, 127.028465, 37.527166, 4326)),
  'bbox_placeholder', false),
 ('changdong', '창동 신경제 중심지', 'POI079', '창동 신경제 중심지', 'CD', '발달상권', '{}',
  extensions.st_setsrid(extensions.st_makepoint(127.054703, 37.656147), 4326),
  extensions.st_multi(extensions.st_makeenvelope(127.042050, 37.651118, 127.066974, 37.662020, 4326)),
  'bbox_placeholder', false)
on conflict (id) do nothing;

-- 4. 임시 구역 12개: 0090 과 같은 2x2 분할 ∩ 상권 경계. qr_token 은 표 기본값(gen_random_bytes 12 → base64url)으로 만든다.
insert into app.zones (id, area_id, zone_no, name, geom, is_provisional, residential_adjacency, adjacency_note)
select a.code_prefix || '-' || q.no, a.id, q.no, a.name || ' ' || q.no || '구역',
       extensions.st_multi(extensions.st_intersection(
         a.geom,
         extensions.st_makeenvelope(
           case when q.no in (1,3) then extensions.st_xmin(a.geom) else (extensions.st_xmin(a.geom) + extensions.st_xmax(a.geom)) / 2 end,
           case when q.no in (3,4) then extensions.st_ymin(a.geom) else (extensions.st_ymin(a.geom) + extensions.st_ymax(a.geom)) / 2 end,
           case when q.no in (1,3) then (extensions.st_xmin(a.geom) + extensions.st_xmax(a.geom)) / 2 else extensions.st_xmax(a.geom) end,
           case when q.no in (3,4) then (extensions.st_ymin(a.geom) + extensions.st_ymax(a.geom)) / 2 else extensions.st_ymax(a.geom) end,
           4326))),
       true, 'one_block', '임시값. DT 작업에서 지도를 보고 다시 정한다'
  from app.areas a cross join (values (1),(2),(3),(4)) as q(no)
 where a.id in ('sadang', 'garosu', 'changdong')
on conflict (id) do nothing;

-- 5. 임시 가게: 구역마다 3곳(0090 과 같은 수), id 는 기존 24곳 뒤 25~60 고정.
--    이름은 0091 규칙(상권 짧은 이름 + 구역 번호 + 가게 A·B·C, 가상 상호). 위치·업태는 load_permits.py --stores 가 인허가로 바꾼다.
insert into app.stores (id, zone_id, display_name, category, geom, is_synthetic, permit_source)
select ('a0000000-0000-4000-8000-0000000000' || lpad((24 + (z.rn - 1) * 3 + s.k)::text, 2, '0'))::uuid,
       z.id,
       (case z.area_id when 'sadang' then '사당 ' when 'garosu' then '가로수길 ' else '창동 ' end)
         || z.zone_no || '구역 가게 ' || chr(64 + s.k),
       '미정', extensions.st_pointonsurface(z.geom), true, '{"dataset":"placeholder"}'
  from (select id, area_id, zone_no, geom,
               row_number() over (order by array_position(array['sadang','garosu','changdong'], area_id), zone_no) as rn
          from app.zones where area_id in ('sadang', 'garosu', 'changdong')) z
  cross join (values (1),(2),(3)) as s(k)
on conflict (id) do nothing;

-- 6. 주거 계수 자리(성수 첫 시드와 같은 '미계산'). collector/compute_residential.py --areas 가 채운다.
insert into app.area_coefficients (area_id, residential_ratio, basis) values
 ('sadang', null, '{"status":"미계산"}'),
 ('garosu', null, '{"status":"미계산"}'),
 ('changdong', null, '{"status":"미계산"}')
on conflict (area_id) do nothing;

-- 7. 운영·당번·구청 계정이 옛 기본값(두 곳)에 묶여 있으면 5곳으로 넓힌다. 가게 계정은 맡은 가게 상권 그대로 둔다. 새 계정은 만들지 않는다.
update app.profiles
   set area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong}'
 where role in ('ops', 'duty', 'gu') and area_ids = '{seongsu-cafe,kondae}'::text[];

-- 8. 자료 출처 설명을 5곳 기준으로(이름·쓰임 글만. 행 수는 load_permits.py 가 다시 센다).
update app.data_sources
   set name = '일반음식점 인허가 정보(성동·광진·동작·관악·서초·강남·도봉·노원구)',
       dataset_id = 'OA-18655, OA-18656 외 LOCALDATA_072404 구별 6종'
 where id = 'permits' and name in ('성동구·광진구 일반음식점 인허가 정보', '일반음식점 인허가 정보(성동·광진·동작·관악·서초·강남·도봉구)');
update app.data_sources
   set use = '운영 상권 5곳 경계(성수카페거리·건대입구역·사당역·가로수길·창동 신경제 중심지)'
 where id = 'places' and use = '성수카페거리·건대입구역 경계';
update app.data_sources
   set period_to = '2026-12-17 00:00+09'
 where id = 'permits' and period_to < '2026-12-17 00:00+09';  -- 새 여섯 구 파일은 12/17에 받았다(성동·광진은 12/16)
