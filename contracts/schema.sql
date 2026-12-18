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
--     트랜잭션마다 `set local role dalbit_api` 로 권한을 내린다(dalbit_api 는 로그인 역할이 아니다.
--     비밀번호·풀러 사용자 정의 역할이 필요 없다. 권한 검사는 dalbit_api 기준으로 그대로 동작한다).
--   * 신고 원문 열, 내 신고 토큰 열은 없다. IP 원본은 저장하지 않는다(해시만, 24시간).
--   * report_events 는 추가만, signals(daily_15) 는 덮어쓰기 금지 — 트리거로 막는다.
--   * 시각은 timestamptz. 한국 시각 판단은 'Asia/Seoul' 로 바꿔서 한다. pg_cron 은 UTC 기준이다.
-- 되돌리기: 개발 중에는 `drop schema app cascade;` 뒤 다시 올린다(운영 DB에서는 금지).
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
    -- 로그인 역할이 아니다(비밀번호 없음). postgres 가 `set local role dalbit_api` 로만 쓴다.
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
  poi_code         text unique check (poi_code ~ '^POI[0-9]{3}$'),
  citydata_area_nm text unique,                    -- API 호출에 쓰는 장소명(달빛야장 6곳은 null)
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
  id                    text primary key check (id ~ '^(SS|KD|SD|GR|CD|KM|SO|SM|SR|CS|SB)-[1-9]$'),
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
  gu         text not null check (gu in ('성동구','광진구','동작구','관악구','서초구','강남구','도봉구','노원구','중랑구')),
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
  area_ids     text[] not null default '{seongsu-cafe,kondae,sadang,garosu,changdong}',  -- 0092에서 5곳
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
  public_code      text not null unique check (public_code ~ '^(SS|KD|SD|GR|CD|KM|SO|SM|SR|CS|SB)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$'),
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

-- 기상청 단기예보(getVilageFcst) 뽑은 값. 신호 계산이 서울시 실시간 날씨가 없거나 오래됐을 때 대체로 쓴다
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
-- prod 는 하루·전체 상한. 상한을 올리는 것은 운영자 승인 사항(settings.ai_budget 수정 기록이 남는다).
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
-- 배포 전에 Supabase 대시보드에서 pg_cron, pg_net 을 켜고 Vault 에 두 비밀을 넣는다:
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
    raise notice 'pg_net 이 꺼져 있다: 수집·분류·신호 호출 작업을 건너뛴다(대체 경로를 쓴다)';
  end if;
end $$;

-- §10 시드 -------------------------------------------------------------
insert into app.settings (key, value, note) values
 ('sla',        '{"ack_min":30,"ack_urgent_min":10,"action_min":120,"action_urgent_min":30,"reply_min":1440}', '팀 제안값. 열람·조치·회신'),
 ('night_rule', '{"enabled":false,"start":"01:00","end":"09:00"}', '시연 설정에서는 끈다(08시 투표)'),
 ('rate_limit', '{"profile":"demo","normal":{"device_10m":3,"device_day":10,"ip_10m":60},"demo":{"device_10m":10,"device_day":50,"ip_10m":300},"login_10m":5}', '요청 한도(프로필별)'),
 ('zone_alert', '{"window_min":10,"threshold":100}', '구역 경보(막지 않고 알림만)'),
 ('grouping',   '{"window_min":30}', '같은 구역·같은 유형 묶기'),
 ('ai',         '{"mode":"mock","jev_model":"jev-1.14.0","luna_model":"gpt-6-luna","jev_timeout_s":1.5,"luna_timeout_s":2.5,"daily_call_cap":2000,"prompt_version":"p1"}', 'mode: live|recorded|mock|fail|off'),
 ('ai_review',  '{"category_p_min":0.8,"urgency_p_min":0.7,"flag_p_min":0.5,"calibrated":false}', '0.8·0.7은 미보정 잠정값'),
 ('ai_budget',  '{"dev_total_cap_usd":5.00,"prod_daily_cap_usd":0.50,"prod_total_cap_usd":3.00,"prod_daily_max_calls":2000}', '개발 누적 5달러 상한(하드 스톱). prod 하루 0.50달러(환경 변수 AI_DAILY_CAP_USD 가 더 작으면 그 값), 전체 3달러, 하루 2000회'),
 ('signal',     '{"rule_version":"v1","weights":{"population":0.5,"residential":0.3,"noise":0.2},"thresholds":{"yellow":40,"red":70},"congest_score":{"여유":10,"보통":40,"약간 붐빔":70,"붐빔":100},"adjacency":{"adjacent":1.0,"one_block":0.6,"apart":0.2},"late_boost":{"from_hour":23,"factor":1.2},"noise_db":{"low":45,"high":65},"weather":{"precip":0.3,"rain_chance_min":60,"below5":0.5,"below10":0.8},"hours":[18,19,20,21,22,23,0,1,2],"sensor_radius_m":300}', '신호 규칙 v1(가중치·임계값)'),
 ('sensor_exclusion', '{"std_7d_min_db":0.5,"missing_rate_max":0.3,"stale_hours":3}', '센서 제외 기준'),
 ('demo',       '{"enabled":true,"banner":"시연 중입니다. 가상 신고 120건(합성데이터)이 섞여 있습니다."}', '대회 뒤 false'),
 ('poll',       '{"reporter_ms":3000,"reporter_slow_ms":15000,"reporter_slow_after_s":600,"staff_ms":3000,"ops_ms":5000,"signal_ms":60000,"scale":1}', '폴링 주기'),
 ('features',   '{"actions":true,"compare":true,"i18n":true,"sandbox":false,"photo":false,"web_push":false,"report_narrative":false,"turnstile":false,"what_if":true,"map":true}', '고도화 기능 스위치')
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

-- 임시 구역 8개: 상권 외곽 사각형을 2x2 로 나눠 상권 경계와 겹친 부분. 이름 뒤 '(임시)'는 화면에서만 붙인다(is_provisional). → 0102 에서 큰길·골목 블록 경계로 바뀐다(§15).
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

-- §11 운영 상권 5곳(2026-12-17) — supabase/migrations/0092_more_areas.sql 과 같다. 위 §2~§5 제약·기본값은 이미 5곳 기준으로 고쳐 두었고,
--     아래 drop/add 는 기존 DB에 덧바를 때를 위한 것(멱등).
-- 0092_more_areas — 운영 상권 2곳 → 5곳 (2026-12-17)
-- 운영 상권을 성수·건대 2곳에서 사당역·가로수길·창동을 더한 5곳으로 늘린다.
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


-- §12 웹 푸시·당번표 자동 교대(2026-12-17) — supabase/migrations/0093_push_roster.sql 과 같다(멱등). 되돌리기: supabase/rollback/0093_push_roster_down.sql
-- 0093_push_roster — 웹 푸시 + 당번표 자동 교대 라우팅 (2026-12-17)
-- 운영자·당번에게 현황과 알림을 실시간으로 보내고, 당번표가 바뀌면 알림 받는 사람도 자동으로 바뀌게 한다.
-- 원칙: 더하기만 한다(옛 API 코드가 그대로 동작). 멱등(if not exists / or replace / on conflict). 되돌리기: supabase/rollback/0093_push_roster_down.sql
--   * 새 표: push_subscriptions(기기), resident_pushes(주민 회신 알림 기록), roster_changes(당번표 바꾼 기록)
--   * notifications 에 열 추가(area_id, count, starts_at, ends_at, dedupe_key, push_state, pushed_at) + kind 3종(shift_start·handover·duty_gap)
--   * 함수: roster_used, duty_gaps, roster_tick, push_recipients, push_pending. sla_tick(운영·당번에게도 기한 알림)과 demo_age(+24시간 즉시 인계) 갈음
--   * 예약: dalbit-roster(1분), dalbit-push(20초, 안 되면 1분)

-- 1. 기기(웹 푸시 구독) -----------------------------------------------------
create table if not exists app.push_subscriptions (
  id         bigint generated always as identity primary key,
  endpoint   text not null check (char_length(endpoint) <= 1000 and endpoint ~ '^https://'),
  p256dh     text not null check (char_length(p256dh) <= 200),
  auth       text not null check (char_length(auth) <= 100),
  user_id    uuid references app.profiles(user_id) on delete cascade,  -- 직원 기기
  report_id  uuid references app.reports(id),                          -- 주민 기기(신고 한 건)
  open_path  text check (open_path is null or (char_length(open_path) <= 300 and open_path ~ '^/s/')),
  created_at timestamptz not null default now(),
  last_ok_at timestamptz,
  fail_count integer not null default 0,
  check ((user_id is null) <> (report_id is null))
);
comment on table app.push_subscriptions is '웹 푸시 기기. 직원(user_id) 또는 주민 신고 한 건(report_id) 중 하나만. 이름·전화는 없다';
-- 직원 기기는 endpoint 하나에 주인 한 명(로그인을 바꾸면 주인이 바뀐다). 주민은 같은 휴대폰으로 신고 여러 건을 받을 수 있어 (endpoint, 신고)로 센다.
create unique index if not exists push_subs_staff_endpoint on app.push_subscriptions (endpoint) where user_id is not null;
create unique index if not exists push_subs_resident_endpoint on app.push_subscriptions (endpoint, report_id) where report_id is not null;
create index if not exists push_subs_user_idx on app.push_subscriptions (user_id) where user_id is not null;
create index if not exists push_subs_report_idx on app.push_subscriptions (report_id) where report_id is not null;

-- 2. 주민 회신 알림 기록(같은 회신 두 번 안 보내기) -----------------------------
create table if not exists app.resident_pushes (
  id         bigint generated always as identity primary key,
  report_id  uuid not null references app.reports(id),
  kind       text not null check (kind in ('final','progress')),
  created_at timestamptz not null default now(),
  push_state text check (push_state in ('sending','done','skipped')),
  pushed_at  timestamptz,
  unique (report_id, kind)
);
create index if not exists resident_pushes_pending on app.resident_pushes (id) where push_state is null;

-- 3. 당번표 바꾼 기록(감사) + 근무 칸 만든 시각 --------------------------------
create table if not exists app.roster_changes (
  id         bigint generated always as identity primary key,
  area_id    text not null references app.areas(id),
  from_at    timestamptz not null,
  to_at      timestamptz not null,
  actor_id   uuid,
  reason     text not null check (reason in ('put','demo_reset','seed')),
  before_n   integer not null,
  after_n    integer not null,
  detail     jsonb not null default '{}',
  created_at timestamptz not null default now()
);
alter table app.duty_roster add column if not exists created_at timestamptz not null default now();
create index if not exists duty_roster_area_end_idx on app.duty_roster (area_id, ends_at);

-- 4. 알림 표 열 추가 ----------------------------------------------------------
alter table app.notifications add column if not exists area_id    text references app.areas(id);
alter table app.notifications add column if not exists count      integer;
alter table app.notifications add column if not exists starts_at  timestamptz;
alter table app.notifications add column if not exists ends_at    timestamptz;   -- 내부용(알림 글의 '~02:00'). 응답에는 안 낸다
alter table app.notifications add column if not exists dedupe_key text;
alter table app.notifications add column if not exists push_state text;
alter table app.notifications add column if not exists pushed_at  timestamptz;
alter table app.notifications drop constraint if exists notifications_push_state_check;
alter table app.notifications add constraint notifications_push_state_check check (push_state in ('sending','done','skipped'));
alter table app.notifications drop constraint if exists notifications_kind_check;
alter table app.notifications add constraint notifications_kind_check check (kind in (
  'new_report','ack_overdue','action_overdue','reply_due_4h','reply_due_1h','escalated','zone_alert','review_needed',
  'shift_start','handover','duty_gap'));
-- 신고가 없는 알림(당번 교대 등)은 report_id 가 null 이라 notifications_dedupe 로 못 막는다 → dedupe_key
create unique index if not exists notifications_dedupe_key on app.notifications (dedupe_key) where dedupe_key is not null and voided_at is null;
create index if not exists notifications_push_pending on app.notifications (id) where push_state is null and voided_at is null;
-- 적용 전 알림은 보내지 않는다(30분 안 것도 옛 알림이다). 처음 적용할 때만(다시 돌려도 보낼 것을 건너뛰지 않게).
do $$
begin
  if not exists (select 1 from app.notifications where push_state is not null) then
    update app.notifications set push_state = 'skipped' where push_state is null;
  end if;
end $$;

-- 5. RLS·권한(0004 방식) --------------------------------------------------------
do $$
declare t text;
begin
  foreach t in array array['push_subscriptions','resident_pushes','roster_changes'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('revoke all on app.%I from public', t);
    execute format('revoke all on app.%I from anon, authenticated', t);
    execute format('drop policy if exists %I on app.%I', 'api_' || t, t);
    execute format('create policy %I on app.%I for all to dalbit_api using (true) with check (true)', 'api_' || t, t);
  end loop;
end $$;
grant select, insert, update, delete on app.push_subscriptions, app.resident_pushes to dalbit_api;
grant select, insert on app.roster_changes to dalbit_api;   -- 추가만
grant usage, select on all sequences in schema app to dalbit_api;

-- 6. 스위치(키 3개가 서버 환경 변수에 있어야 실제로 켜진다) ----------------------------
insert into app.settings (key, value, note)
values ('push', '{"enabled": true}', '웹 푸시 스위치. WEB_PUSH_VAPID_PUBLIC_KEY·PRIVATE_KEY·SUBJECT 가 모두 있어야 켜진다')
on conflict (key) do nothing;

-- 7. 당번표 함수 ---------------------------------------------------------------
-- 근무 칸을 쓰는 상권인가: 앞뒤 7일 안에 칸이 하나라도 있으면 true(아니면 그 상권 당번 전원에게 알린다)
create or replace function app.roster_used(p_area text, p_at timestamptz default now())
returns boolean language sql stable set search_path = app, pg_temp as $$
  select exists (select 1 from app.duty_roster d
                  where d.area_id = p_area and d.starts_at < p_at + interval '7 days' and d.ends_at > p_at - interval '7 days')
$$;

-- [p_from, p_to) 와 겹치는 밤(18:00~06:00 KST) 중 근무 칸이 없는 시간. 시작은 자연 경계(18:00 또는 앞 칸 끝)라 매분 바뀌지 않는다.
create or replace function app.duty_gaps(p_area text, p_from timestamptz, p_to timestamptz)
returns table (starts_at timestamptz, ends_at timestamptz)
language sql stable set search_path = app, pg_temp as $$
  with w as (
    select ((g::date + time '18:00') at time zone 'Asia/Seoul') as ws,
           ((g::date + 1 + time '06:00') at time zone 'Asia/Seoul') as we
      from generate_series(((p_from at time zone 'Asia/Seoul')::date - 1)::timestamp,
                           ((p_to at time zone 'Asia/Seoul')::date)::timestamp, interval '1 day') as g
  ), free as (
    select lower(x) as s, upper(x) as e
      from w,
           unnest(tstzmultirange(tstzrange(w.ws, w.we))
                  - coalesce((select range_agg(tstzrange(d.starts_at, d.ends_at)) from app.duty_roster d
                               where d.area_id = p_area and d.starts_at < w.we and d.ends_at > w.ws), '{}'::tstzmultirange)) as x
     where w.we > p_from and w.ws < p_to
  )
  select s, e from free where e > p_from and s < p_to and e - s >= interval '1 minute' order by s
$$;

-- 당번 교대 점검(1분마다). ① 시작 10분 전 shift_start(주·예비 각자) ② 시작 때 미처리 건이 있으면 새 당번에게 handover
-- ③ 근무 칸을 쓰는 상권에서 지금부터 12시간 안 밤 빈 시간이 있으면 운영에게 duty_gap 한 번
create or replace function app.roster_tick(p_now timestamptz default now())
returns integer language plpgsql set search_path = app, pg_temp as $$
declare
  n integer := 0;
  c integer;
  s record;
  a record;
  open_n integer;
begin
  for s in select d.* from app.duty_roster d
            where d.starts_at > p_now and d.starts_at <= p_now + interval '10 minutes'
  loop
    insert into app.notifications (kind, target_user_id, area_id, starts_at, ends_at, dedupe_key)
    select 'shift_start', u.uid, s.area_id, s.starts_at, s.ends_at,
           'shift:' || s.area_id || ':' || extract(epoch from s.starts_at)::bigint || ':' || u.uid
      from (values (s.user_id), (s.backup_user_id)) as u(uid)
     where u.uid is not null
    on conflict do nothing;
    get diagnostics c = row_count;
    n := n + c;
  end loop;

  -- 미리 잡아 둔 칸만(시연 초기화가 '지금부터' 만든 칸은 created_at >= starts_at 이라 빠진다)
  for s in select d.* from app.duty_roster d
            where d.starts_at <= p_now and d.starts_at > p_now - interval '5 minutes' and d.created_at < d.starts_at
  loop
    select count(*)::int into open_n
      from app.reports r join app.v_report_state v on v.id = r.id
     where r.area_id = s.area_id and r.archived_at is null and not r.is_sandbox and not r.is_synthetic
       and r.created_at <= p_now and v.effective_status in ('received','assigned','acked','resolved');
    if open_n >= 1 then
      insert into app.notifications (kind, target_user_id, area_id, starts_at, ends_at, count, dedupe_key)
      values ('handover', s.user_id, s.area_id, s.starts_at, s.ends_at, open_n,
              'handover:' || s.area_id || ':' || extract(epoch from s.starts_at)::bigint)
      on conflict do nothing;
      get diagnostics c = row_count;
      n := n + c;
    end if;
  end loop;

  for a in select distinct d.area_id from app.duty_roster d
            where d.starts_at < p_now + interval '7 days' and d.ends_at > p_now - interval '7 days'
  loop
    insert into app.notifications (kind, target_role, area_id, starts_at, ends_at, dedupe_key)
    select 'duty_gap', 'ops', a.area_id, g.starts_at, g.ends_at,
           'gap:' || a.area_id || ':' || extract(epoch from g.starts_at)::bigint
      from app.duty_gaps(a.area_id, p_now, p_now + interval '12 hours') g
    on conflict do nothing;
    get diagnostics c = row_count;
    n := n + c;
  end loop;
  return n;
end $$;

-- 알림 한 줄의 받는 사람(직원 user_id, 그 사람에게 보일 역할). 빈 결과 = 푸시 안 함(알림함 행만).
-- 규칙
--   가게(target_store_id) → 그 가게 직원 / 사람(target_user_id) → 그 사람
--   duty → 근무 칸을 쓰면 지금 칸의 주 당번(+ 기한 임박·지남이면 예비). 칸을 쓰는데 지금 비면 당번 전원 + 운영.
--          칸을 안 쓰는 상권이면 그 상권 당번 전원
--   ops  → ack_overdue·action_overdue·escalated·duty_gap·긴급 new_report 만 / gu → escalated 만
--   보관·숨김·가상(합성)·체험 신고는 보내지 않는다
create or replace function app.push_recipients(p_id bigint, p_now timestamptz default now())
returns table (user_id uuid, role text)
language plpgsql stable set search_path = app, pg_temp as $$
declare
  nt     app.notifications;
  rp     app.reports;
  v_area text;
  sh     app.duty_roster;
  used   boolean;
begin
  select * into nt from app.notifications x where x.id = p_id;
  if not found or nt.voided_at is not null then return; end if;
  if nt.report_id is not null then
    select * into rp from app.reports x where x.id = nt.report_id;
    if not found or rp.archived_at is not null or rp.is_sandbox or rp.is_synthetic or rp.status = 'hidden' then return; end if;
    -- 자동 시험(qa/·api/tests)이 만든 신고는 글 앞에 '[QA시험]' 이 붙는다 → 실제 기기를 울리지 않는다
    if rp.text_masked like '[QA시험]%' then return; end if;
    v_area := rp.area_id;
  else
    v_area := nt.area_id;
  end if;

  if nt.target_store_id is not null then
    return query select p.user_id, 'merchant'::text from app.profiles p
                  where p.store_id = nt.target_store_id and p.active and p.role = 'merchant';
  end if;
  if nt.target_user_id is not null then
    return query select p.user_id, p.role::text from app.profiles p where p.user_id = nt.target_user_id and p.active;
  end if;
  if v_area is null then return; end if;

  if nt.target_role = 'duty' then
    used := app.roster_used(v_area, p_now);
    if used then
      select * into sh from app.duty_roster d
       where d.area_id = v_area and d.starts_at <= p_now and d.ends_at > p_now
       order by d.starts_at desc limit 1;
    end if;
    if used and sh.id is not null then
      return query select p.user_id, 'duty'::text from app.profiles p
                    where p.active and p.role = 'duty'
                      and (p.user_id = sh.user_id
                           or (nt.kind in ('ack_overdue','action_overdue','reply_due_1h') and p.user_id = sh.backup_user_id));
    else
      return query select p.user_id, 'duty'::text from app.profiles p
                    where p.active and p.role = 'duty' and v_area = any(p.area_ids);
      if used then  -- 근무 칸을 쓰는데 지금 빈 시간: 운영도 함께
        return query select p.user_id, 'ops'::text from app.profiles p
                      where p.active and p.role = 'ops' and v_area = any(p.area_ids);
      end if;
    end if;
  elsif nt.target_role = 'ops' then
    if nt.kind in ('ack_overdue','action_overdue','escalated','duty_gap') or (nt.kind = 'new_report' and rp.urgency = 'urgent') then
      return query select p.user_id, 'ops'::text from app.profiles p
                    where p.active and p.role = 'ops' and v_area = any(p.area_ids);
    end if;
  elsif nt.target_role = 'gu' then
    if nt.kind = 'escalated' then
      return query select p.user_id, 'gu'::text from app.profiles p
                    where p.active and p.role = 'gu' and v_area = any(p.area_ids);
    end if;
  end if;
end $$;

-- 보낼 것이 있는가(예약 작업이 이게 true 일 때만 API 를 부른다 → 빈 호출로 함수 시간을 쓰지 않는다)
create or replace function app.push_pending()
returns boolean language sql stable set search_path = app, pg_temp as $$
  select coalesce((app.setting('push')->>'enabled')::boolean, false)
     and (exists (select 1 from app.notifications where push_state is null and voided_at is null and created_at > now() - interval '30 minutes')
          or exists (select 1 from app.resident_pushes where push_state is null and created_at > now() - interval '30 minutes'))
$$;

-- 8. 기한 점검: 열람 기한 지남은 운영에게도, 조치 기한 지남은 당번에게도, 자동 인계는 운영에게도 알린다 ----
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
      n := n + app.notify(r.id, 'ack_overdue', 'ops');
    end if;
    if r.resolved_at is null and eff > r.action_due_at then
      n := n + app.notify(r.id, 'action_overdue', 'ops');
      n := n + app.notify(r.id, 'action_overdue', 'duty');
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
      n := n + app.notify(r.id, 'escalated', 'ops');
    end if;
  end loop;
  return n;
end $$;

-- 9. 시연 시간 이동: +24시간(1441분)은 '최종 회신 없이 하루가 지남'을 보여 주는 단추다.
--    운영 시험에서 드러난 문제: 시연 신고에 누가 '진행 안내'를 먼저 보내 두면 replied_at 이 차서 sla_tick 이 인계하지 않았다
--    (진짜 신고의 기한 규칙 — 진행 안내도 첫 회신으로 친다 — 은 그대로 둔다). 시연 신고만, 최종 회신이 없으면 바로 인계한다.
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
    if p_minutes = 1441 then
      select * into r from app.reports where id = p_report;
      if r.status in ('received','assigned','acked','resolved')
         and not exists (select 1 from app.replies x where x.report_id = p_report and x.approved_at is not null
                                                     and coalesce(x.approved_kind, 'final') = 'final') then
        update app.reports set status = 'escalated', escalated_at = now(), updated_at = now(), version = version + 1
         where id = p_report;
        insert into app.report_events (report_id, type, actor_role, detail)
        values (p_report, 'auto_escalated', 'system', jsonb_build_object('demo_shift_min', p_minutes, 'progress_only', true));
        perform app.notify(p_report, 'escalated', 'gu');
        perform app.notify(p_report, 'escalated', 'ops');
      end if;
    end if;
  end if;
  select * into r from app.reports where id = p_report;
  return r;
end $$;

grant execute on function app.roster_used(text, timestamptz), app.duty_gaps(text, timestamptz, timestamptz),
  app.roster_tick(timestamptz), app.push_recipients(bigint, timestamptz), app.push_pending(),
  app.sla_tick(uuid, timestamptz), app.demo_age(uuid, integer, uuid) to dalbit_api;

-- 10. 예약 작업 -----------------------------------------------------------------
do $$
begin
  if not exists (select 1 from pg_extension where extname = 'pg_cron') then
    raise notice 'pg_cron 이 꺼져 있다: 당번 교대·푸시 예약을 건너뛴다';
    return;
  end if;
  perform cron.schedule('dalbit-roster', '* * * * *', $c$select app.roster_tick()$c$);
  if exists (select 1 from pg_extension where extname = 'pg_net') then
    begin
      -- pg_cron 1.5+ 는 초 단위('20 seconds')를 받는다. 안 되면 1분.
      perform cron.schedule('dalbit-push', '20 seconds',
        $c$select app.call_internal('/api/internal/push/dispatch', '{}'::jsonb, 15000) where app.push_pending()$c$);
    exception when others then
      raise notice 'pg_cron 초 단위 예약 실패(%): 1분으로', sqlerrm;
      perform cron.schedule('dalbit-push', '* * * * *',
        $c$select app.call_internal('/api/internal/push/dispatch', '{}'::jsonb, 15000) where app.push_pending()$c$);
    end;
  end if;
end $$;

-- §13 달빛야장 6곳(2026-12-18, P22) — supabase/migrations/0094a_yajang_schema.sql · 0094b_yajang_rows.sql 과 같다(멱등). 위 §3 의 areas·zones·reports·permit_restaurants 정의는 0094a 결과로 고쳐 두었다. 되돌리기: supabase/rollback/0094_yajang_down.sql
-- 0094a_yajang_schema — 달빛야장 6곳용 스키마 (2026-12-18, P22)
-- 스키마만 바꾼다. 행은 0094b. 옛 코드와 같이 있어도 안전하다(기존 5곳 행·값은 건드리지 않는다).
-- 원칙
--   * 멱등: add column if not exists, 제약은 drop if exists 뒤 다시 만든다.
--   * 기존 5곳은 pop_mode='live'(열 기본값), pop_source_area_id=null(자기 자신을 가리키지 않는다). 읽는 쪽은 coalesce(pop_source_area_id, id)로 읽는다.
--   * 되돌리기: supabase/rollback/0094_yajang_down.sql
set lock_timeout = '3s';

-- 1. '상권 1곳 = 실시간 장소 1곳' 풀기: 달빛야장 골목은 서울시 실시간 장소가 없다(poi_code·citydata_area_nm 비어도 된다).
--    UNIQUE와 형식 검사(^POI[0-9]{3}$)는 그대로다. NULL은 여러 개 허용된다.
alter table app.areas alter column poi_code drop not null;
alter table app.areas alter column citydata_area_nm drop not null;

-- 2. 인구 표시 방식. live=자기 실시간 값, borrowed=pop_source_area_id 상권의 실시간 값, pattern=평소 패턴(실시간 아님)
alter table app.areas add column if not exists pop_source_area_id text references app.areas(id);
alter table app.areas add column if not exists pop_mode text not null default 'live';
alter table app.areas drop constraint if exists areas_pop_mode_check;
alter table app.areas add constraint areas_pop_mode_check check (pop_mode in ('live','borrowed','pattern'));
alter table app.areas drop constraint if exists areas_pop_source_check;
alter table app.areas add constraint areas_pop_source_check
  check (pop_mode <> 'borrowed' or (pop_source_area_id is not null and pop_source_area_id <> id));
comment on column app.areas.pop_mode is 'live | borrowed(pop_source_area_id 상권 값을 빌림) | pattern(평소 패턴, 실시간 아님)';
comment on column app.areas.pop_source_area_id is '인구를 빌려 오는 상권 id. live·pattern 은 비움(읽는 쪽은 coalesce(pop_source_area_id, id))';

-- 3. 평소 패턴(pattern 상권용). 서울 생활인구(OA-23016) 11월분의 요일·시각별 평균에서 만든다.
--    level 은 app.city_snapshots.congest_lvl 과 같은 타입·값이다(text, '여유'|'보통'|'약간 붐빔'|'붐빔').
create table if not exists app.area_pop_pattern (
  area_id    text not null references app.areas(id),
  dow        smallint not null check (dow between 0 and 6),     -- 0=월 … 6=일
  hour       smallint not null check (hour between 0 and 23),
  level      text not null check (level in ('여유','보통','약간 붐빔','붐빔')),
  people_avg numeric,
  source     text not null,                                      -- 예: '서울 생활인구(OA-23016)'
  period     text not null,                                      -- 예: '2026-11'
  primary key (area_id, dow, hour)
);
comment on table app.area_pop_pattern is '실시간이 아닌 평소 수준(요일·시각별). pop_mode=pattern 상권만 행이 있다';
alter table app.area_pop_pattern enable row level security;
revoke all on app.area_pop_pattern from public;
revoke all on app.area_pop_pattern from anon, authenticated;
drop policy if exists api_area_pop_pattern on app.area_pop_pattern;
create policy api_area_pop_pattern on app.area_pop_pattern for all to dalbit_api using (true) with check (true);
grant select, insert, update, delete on app.area_pop_pattern to dalbit_api;

-- 4. 접두어·구 이름 제약을 넓힌다(기존 값은 모두 그대로 통과). 새 접두어 6개: KM SO SM SR CS SB
alter table app.zones drop constraint if exists zones_id_check;
alter table app.zones add constraint zones_id_check
  check (id ~ '^(SS|KD|SD|GR|CD|KM|SO|SM|SR|CS|SB)-[1-9]$');
alter table app.reports drop constraint if exists reports_public_code_check;
alter table app.reports add constraint reports_public_code_check
  check (public_code ~ '^(SS|KD|SD|GR|CD|KM|SO|SM|SR|CS|SB)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$');
alter table app.permit_restaurants drop constraint if exists permit_restaurants_gu_check;
alter table app.permit_restaurants add constraint permit_restaurants_gu_check
  check (gu in ('성동구','광진구','동작구','관악구','서초구','강남구','도봉구','노원구','중랑구'));  -- 상봉 먹자골목은 중랑구

-- 5. 기능 스위치: 꺼진 채로 둔다(켜기·끄기는 따로).
update app.settings
   set value = value || '{"yajang":false}'::jsonb, updated_at = now()
 where key = 'features' and not (value ? 'yajang');

reset lock_timeout;

-- 0094b_yajang_rows — 달빛야장 6곳 행 (2026-12-18, P22)
-- 0094a 뒤에, 새 백엔드(features.yajang=false)가 올라간 뒤에만 넣는다. 옛 코드는 DB의 모든 상권을 나열하기 때문이다.
-- 원칙
--   * 기존 5곳 행(상권·구역·가게·계수·신고)은 건드리지 않는다. 예외: 운영·당번·구청 계정 area_ids 에 6곳 덧붙이기(7절).
--   * 멱등: on conflict do nothing(상권만 pop_* 두 열을 갱신 — D0 판정 반영용).
--   * 경계는 D0 boundaries.geojson 값이다(geom_source='D0 boundaries.geojson'). 다시 돌리면 경계·행정동도 이 값으로 맞춘다.
--   * 가게 상호는 가상. 위치·업태는 collector/load_permits.py --stores 가 인허가 실자료로 바꾼다(그 전에는 업태 '미정').
--   * poi_code·citydata_area_nm 은 null(서울시 실시간 장소가 아니다). kind='달빛야장'.

-- 1. 상권 6곳. (id, 이름, 접두어, 주거 비율 행정동, pop_mode, pop_source_area_id, 경계 WKT)
--    경계 = 본선준비/데이터/달빛야장/boundaries.geojson (D0, 2026-12-18). 좌표는 소수 6자리(약 0.1m)로 줄였다.
--    사당1동·창동역은 OA-15560 상권 도형, 나머지 4곳은 팀이 만든 추정 경계(공식 야장 지정 구역이 아니다).
--    판정(실측표.md): 5곳 borrowed(121장소 경계와 겹침·300m 이내), 상봉만 pattern(가장 가까운 POI102까지 1.7km). 상봉 행정동 = 상봉2동 11260590.
--    center = 경계 안의 한 점(st_pointonsurface).
with src(id, name, prefix, dong, pop_mode, pop_src, wkt) as (values
  ('yj-kondae-mat', '건대맛의거리', 'KM', '{11215710}', 'borrowed', 'kondae', 'POLYGON ((127.066267 37.543505, 127.066253 37.543512, 127.066238 37.543519, 127.066223 37.543524, 127.066207 37.543528, 127.066190 37.543530, 127.066174 37.543531, 127.066160 37.543532, 127.066152 37.543532, 127.066138 37.543534, 127.066130 37.543535, 127.066117 37.543538, 127.066109 37.543540, 127.066096 37.543543, 127.066088 37.543546, 127.066075 37.543551, 127.066068 37.543554, 127.066056 37.543559, 127.066049 37.543563, 127.066038 37.543570, 127.066031 37.543574, 127.066021 37.543581, 127.066015 37.543586, 127.066006 37.543594, 127.066000 37.543599, 127.065992 37.543608, 127.065987 37.543613, 127.065980 37.543623, 127.065976 37.543629, 127.065970 37.543639, 127.065967 37.543645, 127.065962 37.543655, 127.065960 37.543661, 127.065956 37.543672, 127.065955 37.543679, 127.065953 37.543690, 127.065952 37.543696, 127.065951 37.543707, 127.065951 37.543714, 127.065952 37.543725, 127.065952 37.543732, 127.065954 37.543742, 127.065956 37.543749, 127.065959 37.543760, 127.065962 37.543766, 127.065966 37.543776, 127.065969 37.543783, 127.065975 37.543793, 127.065979 37.543798, 127.065986 37.543808, 127.065991 37.543814, 127.065999 37.543822, 127.066004 37.543828, 127.066014 37.543836, 127.066020 37.543841, 127.066030 37.543848, 127.066036 37.543852, 127.066047 37.543859, 127.066054 37.543863, 127.066066 37.543868, 127.066073 37.543871, 127.066086 37.543876, 127.066094 37.543879, 127.066107 37.543883, 127.066115 37.543884, 127.066128 37.543887, 127.066136 37.543889, 127.066150 37.543890, 127.066158 37.543891, 127.066172 37.543891, 127.066180 37.543892, 127.066194 37.543891, 127.066203 37.543890, 127.066216 37.543889, 127.066224 37.543888, 127.066225 37.543888, 127.066241 37.543885, 127.066258 37.543884, 127.066274 37.543884, 127.066291 37.543885, 127.066307 37.543888, 127.066323 37.543892, 127.066338 37.543897, 127.066353 37.543903, 127.066367 37.543911, 127.066380 37.543919, 127.066383 37.543921, 127.066389 37.543925, 127.066400 37.543932, 127.066407 37.543936, 127.066419 37.543941, 127.066426 37.543945, 127.066439 37.543949, 127.066446 37.543952, 127.066459 37.543956, 127.066467 37.543958, 127.066481 37.543960, 127.066489 37.543962, 127.066503 37.543963, 127.066511 37.543964, 127.066525 37.543965, 127.066533 37.543965, 127.066547 37.543964, 127.066555 37.543963, 127.066569 37.543962, 127.066577 37.543961, 127.066591 37.543958, 127.066599 37.543956, 127.066612 37.543952, 127.066619 37.543950, 127.066632 37.543945, 127.066639 37.543942, 127.066645 37.543939, 127.066660 37.543933, 127.066675 37.543928, 127.066691 37.543924, 127.066705 37.543922, 127.066713 37.543920, 127.066726 37.543916, 127.066734 37.543914, 127.066747 37.543909, 127.066754 37.543906, 127.066766 37.543900, 127.066776 37.543895, 127.066792 37.543887, 127.066809 37.543881, 127.066826 37.543877, 127.066844 37.543874, 127.066862 37.543873, 127.066865 37.543872, 127.066874 37.543872, 127.066887 37.543870, 127.066895 37.543869, 127.066909 37.543866, 127.066917 37.543864, 127.066930 37.543861, 127.066938 37.543858, 127.066950 37.543854, 127.066958 37.543850, 127.066970 37.543845, 127.066976 37.543842, 127.066988 37.543836, 127.067001 37.543831, 127.067015 37.543826, 127.067023 37.543825, 127.067023 37.543824, 127.067035 37.543822, 127.067048 37.543818, 127.067055 37.543815, 127.067068 37.543811, 127.067075 37.543808, 127.067087 37.543802, 127.067094 37.543798, 127.067105 37.543792, 127.067112 37.543788, 127.067122 37.543780, 127.067128 37.543776, 127.067138 37.543767, 127.067143 37.543762, 127.067151 37.543753, 127.067156 37.543748, 127.067163 37.543739, 127.067167 37.543733, 127.067173 37.543723, 127.067176 37.543717, 127.067181 37.543706, 127.067183 37.543700, 127.067187 37.543689, 127.067188 37.543683, 127.067191 37.543672, 127.067191 37.543672, 127.067193 37.543659, 127.067197 37.543646, 127.067203 37.543633, 127.067210 37.543621, 127.067219 37.543610, 127.067229 37.543599, 127.067240 37.543589, 127.067252 37.543581, 127.067266 37.543573, 127.067280 37.543566, 127.067295 37.543560, 127.067311 37.543556, 127.067320 37.543554, 127.067333 37.543550, 127.067341 37.543548, 127.067353 37.543543, 127.067361 37.543540, 127.067373 37.543534, 127.067380 37.543531, 127.067391 37.543524, 127.067397 37.543520, 127.067408 37.543512, 127.067414 37.543508, 127.067423 37.543500, 127.067428 37.543494, 127.067437 37.543486, 127.067442 37.543480, 127.067452 37.543469, 127.067463 37.543459, 127.067475 37.543450, 127.067489 37.543442, 127.067503 37.543436, 127.067518 37.543430, 127.067534 37.543426, 127.067550 37.543422, 127.067567 37.543421, 127.067583 37.543420, 127.067600 37.543421, 127.067616 37.543423, 127.067633 37.543426, 127.067648 37.543430, 127.067663 37.543436, 127.067678 37.543443, 127.067691 37.543451, 127.067703 37.543460, 127.067707 37.543463, 127.067717 37.543470, 127.067723 37.543474, 127.067734 37.543481, 127.067741 37.543485, 127.067753 37.543490, 127.067760 37.543494, 127.067773 37.543498, 127.067781 37.543501, 127.067794 37.543505, 127.067802 37.543507, 127.067815 37.543509, 127.067823 37.543511, 127.067837 37.543512, 127.067845 37.543513, 127.067859 37.543514, 127.067867 37.543514, 127.067881 37.543513, 127.067890 37.543513, 127.067903 37.543511, 127.067911 37.543510, 127.067925 37.543507, 127.067933 37.543505, 127.067946 37.543502, 127.067954 37.543499, 127.067966 37.543494, 127.067971 37.543493, 127.067986 37.543487, 127.068001 37.543483, 127.068018 37.543479, 127.068021 37.543479, 127.068034 37.543476, 127.068042 37.543474, 127.068055 37.543471, 127.068063 37.543468, 127.068076 37.543463, 127.068083 37.543460, 127.068095 37.543455, 127.068102 37.543451, 127.068113 37.543445, 127.068119 37.543440, 127.068130 37.543433, 127.068136 37.543428, 127.068145 37.543420, 127.068150 37.543415, 127.068159 37.543406, 127.068163 37.543401, 127.068171 37.543391, 127.068175 37.543385, 127.068181 37.543375, 127.068184 37.543369, 127.068185 37.543366, 127.068192 37.543354, 127.068199 37.543342, 127.068208 37.543331, 127.068219 37.543321, 127.068230 37.543312, 127.068242 37.543304, 127.068256 37.543297, 127.068270 37.543290, 127.068285 37.543285, 127.068300 37.543281, 127.068316 37.543278, 127.068332 37.543277, 127.068348 37.543276, 127.068364 37.543277, 127.068380 37.543279, 127.068396 37.543283, 127.068411 37.543287, 127.068420 37.543291, 127.068420 37.543291, 127.068437 37.543297, 127.068444 37.543299, 127.068457 37.543303, 127.068465 37.543305, 127.068479 37.543308, 127.068487 37.543309, 127.068501 37.543311, 127.068509 37.543311, 127.068523 37.543312, 127.068531 37.543312, 127.068545 37.543312, 127.068553 37.543311, 127.068567 37.543309, 127.068575 37.543308, 127.068589 37.543305, 127.068597 37.543304, 127.068610 37.543300, 127.068617 37.543297, 127.068630 37.543293, 127.068637 37.543290, 127.068650 37.543284, 127.068665 37.543277, 127.068680 37.543272, 127.068696 37.543269, 127.068700 37.543268, 127.068703 37.543267, 127.068718 37.543264, 127.068732 37.543262, 127.068747 37.543261, 127.068761 37.543262, 127.068768 37.543262, 127.068776 37.543262, 127.068790 37.543261, 127.068798 37.543261, 127.068812 37.543259, 127.068820 37.543258, 127.068834 37.543255, 127.068842 37.543253, 127.068855 37.543250, 127.068863 37.543247, 127.068875 37.543243, 127.068883 37.543239, 127.068894 37.543234, 127.068901 37.543230, 127.068913 37.543224, 127.068919 37.543219, 127.068929 37.543212, 127.068935 37.543207, 127.068945 37.543199, 127.068950 37.543194, 127.068958 37.543185, 127.068963 37.543180, 127.068970 37.543170, 127.068974 37.543165, 127.068980 37.543155, 127.068983 37.543148, 127.068988 37.543138, 127.068990 37.543132, 127.068994 37.543121, 127.068996 37.543114, 127.068998 37.543104, 127.068999 37.543097, 127.068999 37.543086, 127.068999 37.543079, 127.068999 37.543068, 127.068998 37.543066, 127.068998 37.543053, 127.068999 37.543040, 127.069001 37.543027, 127.069005 37.543014, 127.069010 37.543002, 127.069017 37.542990, 127.069025 37.542979, 127.069035 37.542969, 127.069046 37.542959, 127.069058 37.542950, 127.069071 37.542942, 127.069084 37.542935, 127.069099 37.542930, 127.069114 37.542925, 127.069130 37.542921, 127.069146 37.542919, 127.069162 37.542918, 127.069179 37.542918, 127.069195 37.542920, 127.069211 37.542923, 127.069226 37.542926, 127.069241 37.542932, 127.069256 37.542938, 127.069269 37.542945, 127.069284 37.542954, 127.069291 37.542957, 127.069303 37.542963, 127.069310 37.542966, 127.069322 37.542971, 127.069330 37.542974, 127.069343 37.542977, 127.069351 37.542979, 127.069365 37.542982, 127.069373 37.542983, 127.069386 37.542985, 127.069395 37.542986, 127.069409 37.542986, 127.069417 37.542986, 127.069431 37.542986, 127.069439 37.542985, 127.069453 37.542984, 127.069461 37.542982, 127.069474 37.542980, 127.069482 37.542978, 127.069495 37.542974, 127.069503 37.542972, 127.069516 37.542967, 127.069523 37.542964, 127.069535 37.542958, 127.069542 37.542955, 127.069553 37.542948, 127.069563 37.542942, 127.069563 37.542942, 127.069570 37.542937, 127.069583 37.542930, 127.069595 37.542924, 127.069609 37.542920, 127.069625 37.542914, 127.069641 37.542910, 127.069657 37.542907, 127.069673 37.542905, 127.069689 37.542905, 127.069693 37.542905, 127.069703 37.542904, 127.069720 37.542904, 127.069737 37.542906, 127.069754 37.542909, 127.069770 37.542913, 127.069786 37.542918, 127.069801 37.542925, 127.069815 37.542933, 127.069828 37.542942, 127.069840 37.542952, 127.069850 37.542963, 127.069859 37.542974, 127.069867 37.542987, 127.069873 37.542999, 127.069877 37.543013, 127.069879 37.543026, 127.069880 37.543040, 127.069880 37.543043, 127.069881 37.543054, 127.069882 37.543061, 127.069883 37.543072, 127.069885 37.543078, 127.069888 37.543089, 127.069891 37.543095, 127.069895 37.543106, 127.069899 37.543112, 127.069904 37.543122, 127.069908 37.543128, 127.069915 37.543137, 127.069920 37.543143, 127.069928 37.543152, 127.069933 37.543157, 127.069943 37.543165, 127.069949 37.543170, 127.069959 37.543177, 127.069965 37.543181, 127.069976 37.543188, 127.069983 37.543192, 127.069995 37.543197, 127.070002 37.543201, 127.070015 37.543205, 127.070023 37.543208, 127.070036 37.543212, 127.070044 37.543214, 127.070057 37.543216, 127.070065 37.543218, 127.070079 37.543219, 127.070087 37.543220, 127.070101 37.543221, 127.070106 37.543221, 127.070123 37.543221, 127.070141 37.543224, 127.070157 37.543227, 127.070174 37.543232, 127.070189 37.543238, 127.070204 37.543246, 127.070218 37.543255, 127.070230 37.543264, 127.070241 37.543275, 127.070251 37.543286, 127.070259 37.543299, 127.070266 37.543311, 127.070270 37.543317, 127.070277 37.543326, 127.070282 37.543332, 127.070290 37.543341, 127.070295 37.543346, 127.070305 37.543354, 127.070310 37.543359, 127.070321 37.543366, 127.070327 37.543370, 127.070338 37.543377, 127.070345 37.543381, 127.070357 37.543386, 127.070364 37.543390, 127.070377 37.543394, 127.070384 37.543397, 127.070397 37.543401, 127.070405 37.543403, 127.070419 37.543405, 127.070427 37.543407, 127.070441 37.543408, 127.070449 37.543409, 127.070463 37.543410, 127.070471 37.543410, 127.070485 37.543409, 127.070493 37.543409, 127.070507 37.543407, 127.070515 37.543406, 127.070529 37.543403, 127.070537 37.543401, 127.070550 37.543397, 127.070558 37.543395, 127.070570 37.543390, 127.070578 37.543387, 127.070589 37.543382, 127.070596 37.543378, 127.070608 37.543371, 127.070614 37.543367, 127.070624 37.543360, 127.070630 37.543355, 127.070640 37.543347, 127.070645 37.543342, 127.070653 37.543333, 127.070658 37.543328, 127.070665 37.543318, 127.070669 37.543312, 127.070675 37.543302, 127.070678 37.543296, 127.070684 37.543284, 127.070690 37.543271, 127.070698 37.543260, 127.070708 37.543249, 127.070718 37.543239, 127.070730 37.543229, 127.070743 37.543221, 127.070757 37.543213, 127.070772 37.543207, 127.070787 37.543202, 127.070803 37.543198, 127.070819 37.543196, 127.070836 37.543195, 127.070853 37.543195, 127.070869 37.543196, 127.070886 37.543199, 127.070902 37.543203, 127.070911 37.543205, 127.070919 37.543207, 127.070932 37.543210, 127.070940 37.543211, 127.070954 37.543213, 127.070962 37.543214, 127.070980 37.543214, 127.070997 37.543216, 127.071013 37.543218, 127.071029 37.543222, 127.071044 37.543228, 127.071059 37.543234, 127.071073 37.543241, 127.071086 37.543250, 127.071098 37.543259, 127.071103 37.543264, 127.071109 37.543269, 127.071119 37.543276, 127.071125 37.543280, 127.071136 37.543287, 127.071143 37.543291, 127.071155 37.543296, 127.071163 37.543299, 127.071175 37.543304, 127.071183 37.543307, 127.071196 37.543311, 127.071204 37.543313, 127.071217 37.543315, 127.071225 37.543317, 127.071239 37.543318, 127.071247 37.543319, 127.071261 37.543320, 127.071270 37.543320, 127.071283 37.543319, 127.071292 37.543318, 127.071305 37.543317, 127.071314 37.543316, 127.071327 37.543313, 127.071335 37.543311, 127.071348 37.543307, 127.071356 37.543305, 127.071368 37.543300, 127.071376 37.543297, 127.071388 37.543291, 127.071395 37.543288, 127.071406 37.543281, 127.071412 37.543277, 127.071423 37.543270, 127.071429 37.543265, 127.071438 37.543257, 127.071443 37.543252, 127.071452 37.543243, 127.071456 37.543237, 127.071463 37.543228, 127.071467 37.543222, 127.071473 37.543212, 127.071477 37.543206, 127.071481 37.543196, 127.071484 37.543189, 127.071487 37.543179, 127.071489 37.543172, 127.071491 37.543161, 127.071492 37.543155, 127.071493 37.543144, 127.071493 37.543137, 127.071492 37.543126, 127.071491 37.543119, 127.071489 37.543108, 127.071488 37.543102, 127.071484 37.543091, 127.071482 37.543085, 127.071477 37.543074, 127.071474 37.543068, 127.071468 37.543058, 127.071464 37.543052, 127.071457 37.543043, 127.071453 37.543037, 127.071442 37.543026, 127.071433 37.543015, 127.071425 37.543003, 127.071419 37.542991, 127.071414 37.542978, 127.071411 37.542965, 127.071409 37.542955, 127.071408 37.542948, 127.071404 37.542938, 127.071402 37.542931, 127.071397 37.542921, 127.071394 37.542915, 127.071388 37.542905, 127.071384 37.542899, 127.071377 37.542889, 127.071373 37.542884, 127.071364 37.542875, 127.071359 37.542870, 127.071350 37.542861, 127.071344 37.542857, 127.071334 37.542849, 127.071327 37.542845, 127.071316 37.542838, 127.071309 37.542835, 127.071297 37.542829, 127.071290 37.542826, 127.071287 37.542825, 127.071272 37.542818, 127.071259 37.542811, 127.071246 37.542803, 127.071234 37.542793, 127.071224 37.542783, 127.071214 37.542772, 127.071207 37.542760, 127.071200 37.542748, 127.071195 37.542735, 127.071192 37.542722, 127.071191 37.542709, 127.071191 37.542696, 127.071193 37.542682, 127.071196 37.542669, 127.071201 37.542657, 127.071207 37.542644, 127.071215 37.542632, 127.071218 37.542626, 127.071223 37.542615, 127.071225 37.542609, 127.071229 37.542598, 127.071230 37.542592, 127.071232 37.542581, 127.071233 37.542574, 127.071234 37.542563, 127.071234 37.542557, 127.071233 37.542546, 127.071233 37.542539, 127.071231 37.542528, 127.071229 37.542522, 127.071226 37.542511, 127.071223 37.542505, 127.071219 37.542494, 127.071215 37.542488, 127.071210 37.542478, 127.071206 37.542472, 127.071199 37.542460, 127.071193 37.542448, 127.071191 37.542440, 127.071191 37.542440, 127.071186 37.542426, 127.071184 37.542419, 127.071179 37.542409, 127.071176 37.542403, 127.071170 37.542393, 127.071166 37.542387, 127.071160 37.542377, 127.071155 37.542366, 127.071151 37.542356, 127.071147 37.542341, 127.071145 37.542335, 127.071140 37.542324, 127.071137 37.542318, 127.071131 37.542308, 127.071127 37.542302, 127.071120 37.542293, 127.071116 37.542287, 127.071110 37.542281, 127.071101 37.542270, 127.071093 37.542258, 127.071086 37.542246, 127.071082 37.542233, 127.071079 37.542220, 127.071077 37.542207, 127.071077 37.542207, 127.071076 37.542200, 127.071074 37.542189, 127.071073 37.542183, 127.071069 37.542172, 127.071067 37.542166, 127.071062 37.542155, 127.071059 37.542149, 127.071053 37.542139, 127.071049 37.542133, 127.071042 37.542124, 127.071038 37.542118, 127.071027 37.542107, 127.071027 37.542107, 127.071022 37.542101, 127.071014 37.542091, 127.071007 37.542080, 127.071002 37.542068, 127.070998 37.542056, 127.070995 37.542044, 127.070993 37.542032, 127.070993 37.542025, 127.070992 37.542019, 127.070990 37.542008, 127.070989 37.542001, 127.070985 37.541991, 127.070983 37.541984, 127.070978 37.541974, 127.070975 37.541968, 127.070969 37.541958, 127.070966 37.541952, 127.070963 37.541948, 127.070955 37.541937, 127.070949 37.541924, 127.070944 37.541912, 127.070941 37.541899, 127.070939 37.541885, 127.070939 37.541872, 127.070941 37.541859, 127.070944 37.541846, 127.070949 37.541833, 127.070956 37.541821, 127.070964 37.541809, 127.070972 37.541799, 127.070976 37.541793, 127.070982 37.541783, 127.070985 37.541777, 127.070989 37.541767, 127.070992 37.541760, 127.070995 37.541750, 127.070997 37.541743, 127.070999 37.541732, 127.071000 37.541726, 127.071001 37.541715, 127.071001 37.541708, 127.071000 37.541697, 127.070999 37.541690, 127.070997 37.541679, 127.070996 37.541673, 127.070992 37.541662, 127.070990 37.541656, 127.070985 37.541645, 127.070982 37.541639, 127.070976 37.541629, 127.070972 37.541623, 127.070966 37.541613, 127.070961 37.541602, 127.070957 37.541592, 127.070954 37.541580, 127.070951 37.541573, 127.070947 37.541563, 127.070943 37.541557, 127.070938 37.541547, 127.070934 37.541541, 127.070927 37.541531, 127.070922 37.541526, 127.070915 37.541518, 127.070905 37.541507, 127.070898 37.541495, 127.070891 37.541483, 127.070887 37.541470, 127.070883 37.541457, 127.070882 37.541449, 127.070882 37.541449, 127.070881 37.541439, 127.070879 37.541428, 127.070878 37.541421, 127.070874 37.541411, 127.070872 37.541404, 127.070867 37.541394, 127.070864 37.541388, 127.070858 37.541378, 127.070854 37.541372, 127.070847 37.541362, 127.070843 37.541357, 127.070834 37.541348, 127.070829 37.541343, 127.070820 37.541334, 127.070813 37.541329, 127.070802 37.541319, 127.070793 37.541309, 127.070785 37.541299, 127.070778 37.541288, 127.070772 37.541276, 127.070768 37.541264, 127.070765 37.541251, 127.070764 37.541239, 127.070764 37.541226, 127.070764 37.541219, 127.070765 37.541213, 127.070764 37.541202, 127.070763 37.541195, 127.070761 37.541184, 127.070760 37.541178, 127.070756 37.541167, 127.070754 37.541160, 127.070749 37.541150, 127.070746 37.541144, 127.070740 37.541134, 127.070736 37.541128, 127.070729 37.541119, 127.070725 37.541113, 127.070716 37.541104, 127.070711 37.541099, 127.070702 37.541091, 127.070695 37.541085, 127.070685 37.541076, 127.070675 37.541066, 127.070667 37.541055, 127.070660 37.541044, 127.070655 37.541032, 127.070650 37.541020, 127.070648 37.541008, 127.070646 37.540996, 127.070646 37.540983, 127.070647 37.540970, 127.070647 37.540963, 127.070647 37.540952, 127.070646 37.540946, 127.070644 37.540935, 127.070642 37.540928, 127.070639 37.540917, 127.070637 37.540911, 127.070632 37.540901, 127.070629 37.540895, 127.070623 37.540885, 127.070619 37.540879, 127.070612 37.540869, 127.070607 37.540864, 127.070599 37.540855, 127.070594 37.540850, 127.070585 37.540841, 127.070579 37.540837, 127.070569 37.540829, 127.070562 37.540825, 127.070551 37.540818, 127.070544 37.540815, 127.070532 37.540809, 127.070525 37.540806, 127.070512 37.540801, 127.070505 37.540798, 127.070492 37.540795, 127.070484 37.540793, 127.070470 37.540790, 127.070462 37.540789, 127.070448 37.540787, 127.070440 37.540786, 127.070426 37.540786, 127.070418 37.540786, 127.070404 37.540786, 127.070396 37.540787, 127.070382 37.540788, 127.070374 37.540790, 127.070360 37.540792, 127.070355 37.540794, 127.070339 37.540797, 127.070323 37.540799, 127.070307 37.540799, 127.070291 37.540799, 127.070275 37.540797, 127.070259 37.540794, 127.070243 37.540790, 127.070229 37.540784, 127.070215 37.540778, 127.070201 37.540770, 127.070189 37.540762, 127.070178 37.540752, 127.070168 37.540742, 127.070159 37.540731, 127.070152 37.540720, 127.070146 37.540708, 127.070141 37.540696, 127.070138 37.540683, 127.070136 37.540668, 127.070134 37.540661, 127.070131 37.540651, 127.070128 37.540644, 127.070124 37.540634, 127.070121 37.540628, 127.070115 37.540618, 127.070111 37.540612, 127.070104 37.540602, 127.070099 37.540597, 127.070091 37.540588, 127.070086 37.540583, 127.070076 37.540575, 127.070070 37.540570, 127.070060 37.540562, 127.070054 37.540558, 127.070043 37.540552, 127.070036 37.540548, 127.070024 37.540542, 127.070017 37.540539, 127.070004 37.540534, 127.069996 37.540532, 127.069983 37.540528, 127.069975 37.540526, 127.069962 37.540523, 127.069954 37.540522, 127.069940 37.540520, 127.069932 37.540520, 127.069918 37.540519, 127.069910 37.540519, 127.069896 37.540519, 127.069887 37.540520, 127.069874 37.540522, 127.069866 37.540523, 127.069852 37.540526, 127.069844 37.540527, 127.069831 37.540531, 127.069823 37.540534, 127.069811 37.540538, 127.069803 37.540541, 127.069791 37.540547, 127.069784 37.540551, 127.069773 37.540557, 127.069767 37.540561, 127.069756 37.540569, 127.069751 37.540573, 127.069741 37.540582, 127.069736 37.540587, 127.069728 37.540596, 127.069723 37.540601, 127.069716 37.540611, 127.069712 37.540616, 127.069706 37.540626, 127.069703 37.540632, 127.069698 37.540643, 127.069695 37.540649, 127.069692 37.540660, 127.069690 37.540666, 127.069688 37.540677, 127.069687 37.540684, 127.069687 37.540695, 127.069687 37.540702, 127.069687 37.540713, 127.069688 37.540719, 127.069690 37.540730, 127.069691 37.540737, 127.069695 37.540747, 127.069697 37.540754, 127.069702 37.540764, 127.069705 37.540770, 127.069711 37.540780, 127.069715 37.540786, 127.069722 37.540796, 127.069726 37.540801, 127.069735 37.540810, 127.069740 37.540815, 127.069749 37.540823, 127.069755 37.540828, 127.069765 37.540836, 127.069772 37.540840, 127.069782 37.540846, 127.069794 37.540854, 127.069806 37.540863, 127.069816 37.540873, 127.069825 37.540884, 127.069833 37.540895, 127.069839 37.540906, 127.069844 37.540919, 127.069848 37.540931, 127.069850 37.540944, 127.069850 37.540956, 127.069849 37.540969, 127.069847 37.540982, 127.069844 37.540990, 127.069844 37.540990, 127.069840 37.541004, 127.069838 37.541010, 127.069836 37.541021, 127.069835 37.541025, 127.069833 37.541039, 127.069828 37.541052, 127.069823 37.541065, 127.069815 37.541077, 127.069806 37.541089, 127.069796 37.541099, 127.069784 37.541109, 127.069771 37.541118, 127.069757 37.541126, 127.069742 37.541133, 127.069727 37.541138, 127.069711 37.541142, 127.069694 37.541145, 127.069677 37.541147, 127.069660 37.541147, 127.069643 37.541146, 127.069626 37.541143, 127.069610 37.541139, 127.069594 37.541134, 127.069579 37.541128, 127.069565 37.541120, 127.069552 37.541111, 127.069550 37.541110, 127.069544 37.541106, 127.069533 37.541099, 127.069526 37.541096, 127.069514 37.541090, 127.069506 37.541087, 127.069494 37.541082, 127.069486 37.541079, 127.069473 37.541076, 127.069465 37.541074, 127.069452 37.541071, 127.069444 37.541070, 127.069430 37.541068, 127.069422 37.541067, 127.069408 37.541067, 127.069399 37.541067, 127.069386 37.541067, 127.069377 37.541068, 127.069364 37.541069, 127.069355 37.541070, 127.069342 37.541073, 127.069334 37.541075, 127.069321 37.541079, 127.069313 37.541081, 127.069301 37.541086, 127.069293 37.541089, 127.069281 37.541095, 127.069274 37.541098, 127.069260 37.541107, 127.069260 37.541107, 127.069252 37.541111, 127.069239 37.541117, 127.069226 37.541123, 127.069211 37.541127, 127.069197 37.541130, 127.069182 37.541133, 127.069163 37.541135, 127.069155 37.541136, 127.069142 37.541139, 127.069134 37.541141, 127.069121 37.541144, 127.069113 37.541147, 127.069100 37.541151, 127.069093 37.541155, 127.069081 37.541160, 127.069074 37.541164, 127.069061 37.541171, 127.069051 37.541178, 127.069037 37.541184, 127.069023 37.541189, 127.069009 37.541194, 127.068994 37.541197, 127.068978 37.541199, 127.068963 37.541200, 127.068944 37.541201, 127.068936 37.541202, 127.068922 37.541203, 127.068914 37.541205, 127.068900 37.541207, 127.068892 37.541209, 127.068879 37.541213, 127.068871 37.541215, 127.068859 37.541220, 127.068851 37.541223, 127.068840 37.541229, 127.068833 37.541232, 127.068821 37.541239, 127.068815 37.541243, 127.068805 37.541250, 127.068799 37.541255, 127.068789 37.541263, 127.068784 37.541268, 127.068776 37.541277, 127.068771 37.541283, 127.068764 37.541292, 127.068760 37.541298, 127.068754 37.541308, 127.068751 37.541314, 127.068746 37.541324, 127.068743 37.541331, 127.068740 37.541342, 127.068738 37.541348, 127.068736 37.541359, 127.068735 37.541366, 127.068735 37.541377, 127.068735 37.541383, 127.068735 37.541394, 127.068736 37.541401, 127.068738 37.541412, 127.068740 37.541418, 127.068743 37.541429, 127.068745 37.541435, 127.068750 37.541446, 127.068753 37.541452, 127.068759 37.541462, 127.068763 37.541468, 127.068770 37.541477, 127.068775 37.541483, 127.068783 37.541492, 127.068788 37.541497, 127.068797 37.541505, 127.068803 37.541510, 127.068813 37.541517, 127.068820 37.541522, 127.068831 37.541528, 127.068838 37.541532, 127.068850 37.541538, 127.068857 37.541541, 127.068869 37.541545, 127.068877 37.541548, 127.068890 37.541552, 127.068898 37.541554, 127.068912 37.541557, 127.068920 37.541558, 127.068934 37.541560, 127.068942 37.541560, 127.068956 37.541561, 127.068957 37.541561, 127.068973 37.541561, 127.068990 37.541564, 127.069006 37.541567, 127.069022 37.541571, 127.069037 37.541577, 127.069051 37.541584, 127.069064 37.541592, 127.069076 37.541601, 127.069088 37.541611, 127.069097 37.541621, 127.069106 37.541633, 127.069113 37.541645, 127.069114 37.541646, 127.069120 37.541656, 127.069124 37.541662, 127.069131 37.541672, 127.069135 37.541677, 127.069136 37.541678, 127.069144 37.541688, 127.069151 37.541698, 127.069157 37.541709, 127.069162 37.541721, 127.069166 37.541732, 127.069166 37.541735, 127.069170 37.541746, 127.069172 37.541752, 127.069177 37.541763, 127.069180 37.541769, 127.069186 37.541779, 127.069190 37.541785, 127.069197 37.541794, 127.069199 37.541796, 127.069207 37.541808, 127.069214 37.541820, 127.069220 37.541833, 127.069224 37.541846, 127.069226 37.541859, 127.069227 37.541872, 127.069226 37.541885, 127.069224 37.541896, 127.069224 37.541907, 127.069224 37.541914, 127.069224 37.541925, 127.069225 37.541931, 127.069227 37.541942, 127.069229 37.541949, 127.069232 37.541959, 127.069234 37.541966, 127.069239 37.541976, 127.069242 37.541982, 127.069248 37.541992, 127.069252 37.541998, 127.069259 37.542008, 127.069263 37.542013, 127.069272 37.542022, 127.069277 37.542027, 127.069286 37.542036, 127.069292 37.542040, 127.069302 37.542048, 127.069310 37.542053, 127.069321 37.542061, 127.069331 37.542069, 127.069340 37.542079, 127.069348 37.542089, 127.069355 37.542099, 127.069356 37.542101, 127.069360 37.542106, 127.069367 37.542116, 127.069371 37.542121, 127.069378 37.542129, 127.069386 37.542138, 127.069393 37.542148, 127.069399 37.542159, 127.069404 37.542170, 127.069405 37.542172, 127.069409 37.542187, 127.069411 37.542202, 127.069412 37.542217, 127.069410 37.542231, 127.069409 37.542235, 127.069408 37.542241, 127.069408 37.542252, 127.069408 37.542259, 127.069408 37.542270, 127.069409 37.542277, 127.069411 37.542288, 127.069413 37.542294, 127.069415 37.542307, 127.069416 37.542321, 127.069415 37.542334, 127.069412 37.542347, 127.069408 37.542360, 127.069402 37.542372, 127.069395 37.542384, 127.069387 37.542396, 127.069377 37.542406, 127.069365 37.542416, 127.069353 37.542425, 127.069340 37.542433, 127.069330 37.542438, 127.069319 37.542444, 127.069312 37.542449, 127.069302 37.542456, 127.069296 37.542461, 127.069293 37.542463, 127.069282 37.542472, 127.069270 37.542480, 127.069258 37.542486, 127.069245 37.542492, 127.069231 37.542497, 127.069216 37.542501, 127.069214 37.542502, 127.069200 37.542506, 127.069193 37.542508, 127.069180 37.542513, 127.069173 37.542516, 127.069161 37.542522, 127.069154 37.542525, 127.069143 37.542532, 127.069136 37.542536, 127.069126 37.542543, 127.069120 37.542548, 127.069111 37.542556, 127.069105 37.542561, 127.069097 37.542570, 127.069092 37.542576, 127.069085 37.542585, 127.069081 37.542591, 127.069080 37.542592, 127.069072 37.542604, 127.069063 37.542616, 127.069051 37.542626, 127.069039 37.542636, 127.069026 37.542644, 127.069011 37.542652, 127.068996 37.542658, 127.068980 37.542663, 127.068963 37.542666, 127.068946 37.542668, 127.068929 37.542669, 127.068912 37.542669, 127.068895 37.542667, 127.068878 37.542663, 127.068867 37.542660, 127.068867 37.542660, 127.068850 37.542655, 127.068842 37.542653, 127.068828 37.542651, 127.068820 37.542649, 127.068806 37.542648, 127.068798 37.542647, 127.068784 37.542646, 127.068776 37.542646, 127.068762 37.542647, 127.068754 37.542647, 127.068740 37.542649, 127.068732 37.542650, 127.068718 37.542653, 127.068710 37.542655, 127.068697 37.542658, 127.068690 37.542661, 127.068677 37.542666, 127.068670 37.542669, 127.068658 37.542674, 127.068653 37.542677, 127.068636 37.542685, 127.068618 37.542691, 127.068599 37.542696, 127.068590 37.542697, 127.068582 37.542699, 127.068569 37.542703, 127.068562 37.542705, 127.068549 37.542710, 127.068542 37.542713, 127.068530 37.542719, 127.068523 37.542722, 127.068512 37.542729, 127.068505 37.542733, 127.068495 37.542741, 127.068489 37.542745, 127.068477 37.542754, 127.068463 37.542762, 127.068449 37.542769, 127.068439 37.542772, 127.068439 37.542773, 127.068422 37.542779, 127.068415 37.542782, 127.068403 37.542787, 127.068396 37.542791, 127.068393 37.542793, 127.068380 37.542800, 127.068367 37.542806, 127.068353 37.542810, 127.068339 37.542814, 127.068324 37.542817, 127.068312 37.542819, 127.068298 37.542821, 127.068290 37.542823, 127.068277 37.542827, 127.068269 37.542830, 127.068257 37.542834, 127.068249 37.542837, 127.068238 37.542843, 127.068231 37.542847, 127.068219 37.542853, 127.068211 37.542859, 127.068198 37.542866, 127.068183 37.542873, 127.068168 37.542879, 127.068152 37.542883, 127.068136 37.542886, 127.068120 37.542888, 127.068103 37.542889, 127.068099 37.542889, 127.068085 37.542889, 127.068077 37.542890, 127.068063 37.542892, 127.068055 37.542893, 127.068041 37.542895, 127.068033 37.542897, 127.068020 37.542901, 127.068013 37.542904, 127.068000 37.542908, 127.067993 37.542911, 127.067981 37.542917, 127.067974 37.542921, 127.067963 37.542927, 127.067956 37.542931, 127.067946 37.542939, 127.067940 37.542943, 127.067930 37.542952, 127.067922 37.542959, 127.067922 37.542959, 127.067915 37.542966, 127.067902 37.542976, 127.067889 37.542985, 127.067874 37.542992, 127.067858 37.542998, 127.067841 37.543003, 127.067824 37.543007, 127.067807 37.543009, 127.067790 37.543010, 127.067780 37.543010, 127.067766 37.543010, 127.067758 37.543011, 127.067744 37.543012, 127.067736 37.543014, 127.067723 37.543016, 127.067715 37.543018, 127.067701 37.543022, 127.067694 37.543024, 127.067681 37.543029, 127.067674 37.543032, 127.067662 37.543038, 127.067655 37.543041, 127.067644 37.543048, 127.067637 37.543052, 127.067627 37.543059, 127.067621 37.543064, 127.067612 37.543072, 127.067606 37.543077, 127.067598 37.543086, 127.067593 37.543092, 127.067586 37.543101, 127.067582 37.543107, 127.067576 37.543117, 127.067573 37.543123, 127.067567 37.543137, 127.067567 37.543137, 127.067563 37.543144, 127.067556 37.543156, 127.067547 37.543168, 127.067537 37.543178, 127.067526 37.543188, 127.067514 37.543197, 127.067500 37.543205, 127.067486 37.543212, 127.067471 37.543217, 127.067455 37.543222, 127.067439 37.543225, 127.067423 37.543227, 127.067406 37.543227, 127.067389 37.543227, 127.067373 37.543225, 127.067357 37.543221, 127.067341 37.543217, 127.067335 37.543215, 127.067322 37.543211, 127.067314 37.543209, 127.067301 37.543206, 127.067293 37.543205, 127.067279 37.543203, 127.067271 37.543203, 127.067257 37.543202, 127.067248 37.543202, 127.067234 37.543203, 127.067226 37.543203, 127.067212 37.543205, 127.067204 37.543206, 127.067191 37.543209, 127.067183 37.543210, 127.067170 37.543214, 127.067162 37.543217, 127.067149 37.543221, 127.067142 37.543224, 127.067130 37.543230, 127.067123 37.543234, 127.067112 37.543240, 127.067106 37.543244, 127.067095 37.543252, 127.067089 37.543257, 127.067080 37.543265, 127.067075 37.543270, 127.067066 37.543279, 127.067062 37.543284, 127.067054 37.543294, 127.067050 37.543299, 127.067044 37.543309, 127.067041 37.543316, 127.067037 37.543326, 127.067034 37.543332, 127.067031 37.543343, 127.067029 37.543349, 127.067027 37.543360, 127.067027 37.543360, 127.067024 37.543374, 127.067020 37.543386, 127.067015 37.543399, 127.067007 37.543411, 127.066999 37.543422, 127.066989 37.543433, 127.066977 37.543443, 127.066965 37.543452, 127.066952 37.543459, 127.066937 37.543466, 127.066922 37.543472, 127.066907 37.543476, 127.066897 37.543478, 127.066884 37.543482, 127.066868 37.543486, 127.066852 37.543488, 127.066835 37.543490, 127.066819 37.543490, 127.066802 37.543488, 127.066786 37.543486, 127.066770 37.543482, 127.066754 37.543477, 127.066740 37.543470, 127.066726 37.543463, 127.066713 37.543454, 127.066703 37.543447, 127.066696 37.543443, 127.066685 37.543436, 127.066678 37.543432, 127.066666 37.543427, 127.066659 37.543423, 127.066647 37.543419, 127.066639 37.543416, 127.066626 37.543412, 127.066618 37.543410, 127.066605 37.543408, 127.066596 37.543406, 127.066583 37.543405, 127.066574 37.543404, 127.066560 37.543403, 127.066552 37.543403, 127.066538 37.543404, 127.066530 37.543404, 127.066516 37.543406, 127.066508 37.543407, 127.066495 37.543410, 127.066487 37.543412, 127.066474 37.543415, 127.066466 37.543418, 127.066453 37.543423, 127.066446 37.543426, 127.066434 37.543431, 127.066427 37.543435, 127.066411 37.543443, 127.066393 37.543449, 127.066380 37.543452, 127.066380 37.543452, 127.066368 37.543455, 127.066355 37.543459, 127.066347 37.543461, 127.066335 37.543466, 127.066327 37.543469, 127.066315 37.543475, 127.066308 37.543478, 127.066297 37.543485, 127.066291 37.543489, 127.066280 37.543497, 127.066267 37.543505))'),
  ('yj-sadang-orak', '사당오락달빛야장', 'SO', '{11620630}', 'borrowed', 'sadang', 'POLYGON ((126.977787 37.475629, 126.977771 37.475633, 126.977755 37.475636, 126.977738 37.475637, 126.977722 37.475637, 126.977705 37.475635, 126.977689 37.475633, 126.977673 37.475629, 126.977670 37.475628, 126.977662 37.475626, 126.977648 37.475623, 126.977640 37.475622, 126.977627 37.475620, 126.977618 37.475620, 126.977604 37.475619, 126.977596 37.475619, 126.977582 37.475619, 126.977574 37.475620, 126.977560 37.475622, 126.977552 37.475623, 126.977539 37.475625, 126.977531 37.475627, 126.977517 37.475631, 126.977510 37.475633, 126.977497 37.475638, 126.977490 37.475641, 126.977478 37.475647, 126.977471 37.475651, 126.977460 37.475657, 126.977453 37.475661, 126.977443 37.475669, 126.977437 37.475673, 126.977428 37.475681, 126.977422 37.475687, 126.977414 37.475695, 126.977409 37.475701, 126.977402 37.475710, 126.977398 37.475716, 126.977392 37.475726, 126.977389 37.475732, 126.977384 37.475743, 126.977382 37.475749, 126.977378 37.475760, 126.977377 37.475766, 126.977375 37.475777, 126.977374 37.475784, 126.977373 37.475795, 126.977373 37.475801, 126.977374 37.475812, 126.977374 37.475819, 126.977376 37.475830, 126.977378 37.475836, 126.977381 37.475847, 126.977384 37.475854, 126.977388 37.475864, 126.977391 37.475870, 126.977397 37.475880, 126.977401 37.475886, 126.977408 37.475895, 126.977413 37.475901, 126.977421 37.475910, 126.977426 37.475915, 126.977435 37.475923, 126.977441 37.475928, 126.977451 37.475935, 126.977458 37.475940, 126.977469 37.475946, 126.977476 37.475950, 126.977488 37.475956, 126.977495 37.475959, 126.977507 37.475964, 126.977515 37.475966, 126.977528 37.475970, 126.977536 37.475972, 126.977550 37.475975, 126.977558 37.475976, 126.977571 37.475978, 126.977580 37.475978, 126.977594 37.475979, 126.977602 37.475979, 126.977616 37.475979, 126.977624 37.475978, 126.977638 37.475976, 126.977646 37.475975, 126.977659 37.475973, 126.977667 37.475971, 126.977678 37.475968, 126.977694 37.475964, 126.977710 37.475961, 126.977727 37.475960, 126.977743 37.475960, 126.977760 37.475962, 126.977776 37.475964, 126.977792 37.475968, 126.977795 37.475969, 126.977803 37.475971, 126.977817 37.475974, 126.977825 37.475975, 126.977839 37.475977, 126.977847 37.475978, 126.977861 37.475978, 126.977869 37.475978, 126.977883 37.475978, 126.977891 37.475977, 126.977905 37.475976, 126.977913 37.475974, 126.977927 37.475972, 126.977935 37.475970, 126.977948 37.475966, 126.977955 37.475964, 126.977968 37.475959, 126.977975 37.475956, 126.977979 37.475954, 126.977994 37.475948, 126.978010 37.475943, 126.978026 37.475939, 126.978043 37.475936, 126.978060 37.475935, 126.978077 37.475936, 126.978094 37.475937, 126.978111 37.475940, 126.978127 37.475945, 126.978143 37.475950, 126.978158 37.475957, 126.978172 37.475965, 126.978184 37.475974, 126.978196 37.475984, 126.978206 37.475995, 126.978215 37.476007, 126.978222 37.476019, 126.978228 37.476032, 126.978229 37.476034, 126.978233 37.476044, 126.978236 37.476050, 126.978242 37.476060, 126.978246 37.476066, 126.978253 37.476075, 126.978258 37.476081, 126.978266 37.476090, 126.978271 37.476095, 126.978280 37.476103, 126.978286 37.476108, 126.978297 37.476115, 126.978303 37.476120, 126.978314 37.476126, 126.978321 37.476130, 126.978333 37.476136, 126.978340 37.476139, 126.978353 37.476144, 126.978360 37.476146, 126.978373 37.476150, 126.978381 37.476152, 126.978395 37.476155, 126.978403 37.476156, 126.978417 37.476158, 126.978425 37.476158, 126.978439 37.476159, 126.978447 37.476159, 126.978461 37.476159, 126.978469 37.476158, 126.978487 37.476156, 126.978487 37.476156, 126.978500 37.476155, 126.978520 37.476154, 126.978539 37.476156, 126.978540 37.476156, 126.978548 37.476157, 126.978562 37.476157, 126.978570 37.476157, 126.978584 37.476157, 126.978592 37.476156, 126.978605 37.476155, 126.978622 37.476154, 126.978638 37.476154, 126.978655 37.476155, 126.978662 37.476156, 126.978671 37.476157, 126.978684 37.476157, 126.978693 37.476157, 126.978707 37.476157, 126.978715 37.476156, 126.978729 37.476155, 126.978737 37.476153, 126.978750 37.476151, 126.978758 37.476149, 126.978771 37.476145, 126.978779 37.476143, 126.978792 37.476138, 126.978799 37.476135, 126.978811 37.476129, 126.978818 37.476126, 126.978829 37.476119, 126.978835 37.476115, 126.978846 37.476108, 126.978852 37.476103, 126.978861 37.476095, 126.978866 37.476090, 126.978875 37.476081, 126.978879 37.476075, 126.978887 37.476066, 126.978890 37.476060, 126.978896 37.476050, 126.978900 37.476044, 126.978904 37.476034, 126.978907 37.476027, 126.978910 37.476017, 126.978912 37.476010, 126.978914 37.475999, 126.978915 37.475996, 126.978917 37.475983, 126.978921 37.475970, 126.978927 37.475958, 126.978934 37.475946, 126.978943 37.475934, 126.978953 37.475924, 126.978964 37.475914, 126.978976 37.475905, 126.978990 37.475897, 126.978998 37.475893, 126.979009 37.475886, 126.979016 37.475882, 126.979026 37.475875, 126.979032 37.475870, 126.979041 37.475862, 126.979047 37.475857, 126.979055 37.475848, 126.979060 37.475842, 126.979067 37.475833, 126.979071 37.475827, 126.979077 37.475817, 126.979080 37.475811, 126.979085 37.475801, 126.979087 37.475794, 126.979091 37.475784, 126.979092 37.475777, 126.979094 37.475766, 126.979095 37.475760, 126.979096 37.475749, 126.979096 37.475742, 126.979096 37.475731, 126.979094 37.475721, 126.979095 37.475721, 126.979094 37.475714, 126.979094 37.475700, 126.979096 37.475687, 126.979099 37.475674, 126.979104 37.475662, 126.979110 37.475649, 126.979118 37.475638, 126.979127 37.475627, 126.979138 37.475616, 126.979150 37.475607, 126.979163 37.475599, 126.979177 37.475591, 126.979191 37.475585, 126.979207 37.475580, 126.979223 37.475576, 126.979239 37.475574, 126.979256 37.475573, 126.979267 37.475573, 126.979267 37.475573, 126.979280 37.475573, 126.979294 37.475572, 126.979302 37.475572, 126.979316 37.475570, 126.979318 37.475570, 126.979335 37.475568, 126.979353 37.475567, 126.979370 37.475568, 126.979387 37.475570, 126.979404 37.475574, 126.979420 37.475579, 126.979435 37.475585, 126.979450 37.475593, 126.979463 37.475602, 126.979476 37.475611, 126.979487 37.475622, 126.979496 37.475634, 126.979505 37.475645, 126.979509 37.475651, 126.979517 37.475660, 126.979523 37.475665, 126.979532 37.475673, 126.979538 37.475678, 126.979548 37.475685, 126.979554 37.475689, 126.979566 37.475696, 126.979576 37.475702, 126.979576 37.475702, 126.979584 37.475706, 126.979596 37.475714, 126.979607 37.475722, 126.979617 37.475732, 126.979626 37.475742, 126.979634 37.475753, 126.979640 37.475764, 126.979645 37.475776, 126.979646 37.475778, 126.979651 37.475788, 126.979654 37.475794, 126.979660 37.475804, 126.979664 37.475810, 126.979671 37.475819, 126.979675 37.475825, 126.979683 37.475834, 126.979689 37.475839, 126.979698 37.475847, 126.979704 37.475852, 126.979714 37.475859, 126.979720 37.475864, 126.979731 37.475870, 126.979738 37.475874, 126.979750 37.475880, 126.979757 37.475883, 126.979770 37.475888, 126.979778 37.475890, 126.979795 37.475895, 126.979795 37.475895, 126.979804 37.475898, 126.979819 37.475904, 126.979832 37.475910, 126.979845 37.475918, 126.979857 37.475926, 126.979868 37.475935, 126.979878 37.475945, 126.979887 37.475956, 126.979894 37.475968, 126.979900 37.475979, 126.979904 37.475992, 126.979907 37.476004, 126.979909 37.476017, 126.979909 37.476023, 126.979910 37.476030, 126.979912 37.476041, 126.979913 37.476047, 126.979916 37.476058, 126.979919 37.476064, 126.979923 37.476075, 126.979927 37.476081, 126.979932 37.476091, 126.979936 37.476097, 126.979943 37.476106, 126.979948 37.476112, 126.979956 37.476121, 126.979961 37.476126, 126.979971 37.476134, 126.979977 37.476139, 126.979987 37.476146, 126.979993 37.476151, 126.980004 37.476157, 126.980011 37.476161, 126.980023 37.476167, 126.980030 37.476170, 126.980043 37.476175, 126.980050 37.476177, 126.980064 37.476181, 126.980071 37.476183, 126.980085 37.476186, 126.980093 37.476187, 126.980107 37.476189, 126.980115 37.476189, 126.980129 37.476190, 126.980137 37.476190, 126.980151 37.476189, 126.980159 37.476189, 126.980173 37.476187, 126.980181 37.476186, 126.980195 37.476183, 126.980203 37.476182, 126.980208 37.476180, 126.980225 37.476176, 126.980243 37.476173, 126.980261 37.476172, 126.980279 37.476173, 126.980297 37.476175, 126.980308 37.476177, 126.980308 37.476177, 126.980326 37.476181, 126.980334 37.476182, 126.980348 37.476184, 126.980356 37.476184, 126.980370 37.476185, 126.980378 37.476185, 126.980392 37.476184, 126.980400 37.476184, 126.980414 37.476182, 126.980422 37.476181, 126.980436 37.476178, 126.980444 37.476177, 126.980457 37.476173, 126.980464 37.476170, 126.980477 37.476166, 126.980478 37.476165, 126.980493 37.476160, 126.980509 37.476155, 126.980525 37.476152, 126.980542 37.476150, 126.980558 37.476150, 126.980570 37.476150, 126.980584 37.476149, 126.980592 37.476149, 126.980606 37.476147, 126.980614 37.476146, 126.980627 37.476143, 126.980635 37.476141, 126.980652 37.476136, 126.980652 37.476136, 126.980665 37.476133, 126.980683 37.476130, 126.980701 37.476128, 126.980719 37.476128, 126.980737 37.476129, 126.980753 37.476131, 126.980761 37.476132, 126.980775 37.476133, 126.980783 37.476133, 126.980797 37.476132, 126.980805 37.476132, 126.980819 37.476130, 126.980827 37.476129, 126.980841 37.476126, 126.980849 37.476124, 126.980862 37.476121, 126.980870 37.476118, 126.980882 37.476113, 126.980890 37.476110, 126.980901 37.476105, 126.980908 37.476101, 126.980920 37.476094, 126.980926 37.476090, 126.980936 37.476083, 126.980942 37.476078, 126.980952 37.476070, 126.980957 37.476065, 126.980965 37.476056, 126.980970 37.476051, 126.980977 37.476041, 126.980981 37.476035, 126.980987 37.476025, 126.980990 37.476019, 126.980995 37.476009, 126.980998 37.476003, 126.981001 37.475992, 126.981003 37.475985, 126.981005 37.475974, 126.981006 37.475968, 126.981006 37.475957, 126.981006 37.475950, 126.981006 37.475939, 126.981005 37.475933, 126.981005 37.475932, 126.981003 37.475920, 126.981004 37.475907, 126.981005 37.475894, 126.981008 37.475881, 126.981013 37.475869, 126.981019 37.475857, 126.981026 37.475846, 126.981035 37.475835, 126.981045 37.475825, 126.981056 37.475816, 126.981068 37.475807, 126.981081 37.475800, 126.981095 37.475793, 126.981110 37.475788, 126.981125 37.475784, 126.981141 37.475781, 126.981151 37.475779, 126.981165 37.475776, 126.981173 37.475774, 126.981186 37.475771, 126.981194 37.475768, 126.981206 37.475764, 126.981214 37.475761, 126.981226 37.475755, 126.981233 37.475751, 126.981244 37.475745, 126.981250 37.475741, 126.981260 37.475733, 126.981266 37.475729, 126.981276 37.475720, 126.981281 37.475715, 126.981289 37.475706, 126.981294 37.475701, 126.981301 37.475691, 126.981305 37.475686, 126.981311 37.475676, 126.981314 37.475670, 126.981319 37.475659, 126.981322 37.475653, 126.981325 37.475642, 126.981327 37.475636, 126.981329 37.475625, 126.981330 37.475618, 126.981330 37.475607, 126.981331 37.475600, 126.981330 37.475589, 126.981329 37.475583, 126.981327 37.475572, 126.981326 37.475565, 126.981322 37.475555, 126.981320 37.475548, 126.981314 37.475535, 126.981309 37.475522, 126.981306 37.475509, 126.981305 37.475496, 126.981305 37.475483, 126.981307 37.475470, 126.981310 37.475457, 126.981313 37.475449, 126.981314 37.475442, 126.981316 37.475431, 126.981317 37.475425, 126.981318 37.475410, 126.981318 37.475410, 126.981319 37.475401, 126.981321 37.475388, 126.981325 37.475375, 126.981327 37.475371, 126.981330 37.475360, 126.981332 37.475354, 126.981334 37.475343, 126.981335 37.475336, 126.981336 37.475325, 126.981336 37.475324, 126.981337 37.475310, 126.981339 37.475297, 126.981343 37.475284, 126.981344 37.475282, 126.981348 37.475272, 126.981349 37.475265, 126.981351 37.475254, 126.981352 37.475248, 126.981353 37.475237, 126.981353 37.475230, 126.981352 37.475219, 126.981352 37.475212, 126.981350 37.475202, 126.981348 37.475195, 126.981347 37.475191, 126.981344 37.475179, 126.981342 37.475166, 126.981342 37.475154, 126.981343 37.475141, 126.981346 37.475129, 126.981350 37.475117, 126.981356 37.475106, 126.981362 37.475094, 126.981365 37.475090, 126.981371 37.475080, 126.981375 37.475074, 126.981379 37.475064, 126.981382 37.475057, 126.981385 37.475047, 126.981387 37.475040, 126.981389 37.475029, 126.981390 37.475023, 126.981391 37.475012, 126.981391 37.475005, 126.981391 37.475003, 126.981391 37.474991, 126.981392 37.474979, 126.981395 37.474967, 126.981398 37.474955, 126.981404 37.474944, 126.981405 37.474943, 126.981409 37.474932, 126.981412 37.474926, 126.981415 37.474915, 126.981417 37.474909, 126.981419 37.474898, 126.981420 37.474891, 126.981421 37.474880, 126.981421 37.474874, 126.981421 37.474863, 126.981423 37.474852, 126.981426 37.474841, 126.981431 37.474826, 126.981432 37.474820, 126.981434 37.474809, 126.981435 37.474802, 126.981436 37.474791, 126.981436 37.474785, 126.981436 37.474774, 126.981435 37.474767, 126.981433 37.474756, 126.981431 37.474750, 126.981428 37.474739, 126.981426 37.474732, 126.981421 37.474722, 126.981418 37.474716, 126.981412 37.474706, 126.981408 37.474700, 126.981401 37.474690, 126.981396 37.474685, 126.981388 37.474676, 126.981383 37.474671, 126.981374 37.474663, 126.981368 37.474658, 126.981358 37.474650, 126.981351 37.474646, 126.981340 37.474640, 126.981333 37.474636, 126.981321 37.474630, 126.981314 37.474627, 126.981302 37.474622, 126.981294 37.474620, 126.981281 37.474616, 126.981273 37.474614, 126.981260 37.474611, 126.981251 37.474610, 126.981238 37.474608, 126.981229 37.474607, 126.981216 37.474607, 126.981207 37.474607, 126.981193 37.474607, 126.981185 37.474608, 126.981171 37.474609, 126.981163 37.474611, 126.981150 37.474613, 126.981142 37.474615, 126.981129 37.474619, 126.981121 37.474621, 126.981108 37.474626, 126.981101 37.474629, 126.981089 37.474635, 126.981082 37.474638, 126.981071 37.474645, 126.981065 37.474649, 126.981054 37.474657, 126.981048 37.474661, 126.981039 37.474669, 126.981034 37.474674, 126.981025 37.474683, 126.981021 37.474689, 126.981013 37.474698, 126.981009 37.474704, 126.981003 37.474714, 126.981000 37.474720, 126.980995 37.474731, 126.980993 37.474737, 126.980990 37.474748, 126.980988 37.474754, 126.980986 37.474765, 126.980985 37.474772, 126.980984 37.474783, 126.980984 37.474789, 126.980983 37.474800, 126.980982 37.474811, 126.980979 37.474822, 126.980974 37.474837, 126.980972 37.474843, 126.980970 37.474854, 126.980969 37.474860, 126.980969 37.474871, 126.980969 37.474878, 126.980969 37.474880, 126.980969 37.474892, 126.980967 37.474904, 126.980965 37.474916, 126.980961 37.474928, 126.980956 37.474939, 126.980955 37.474940, 126.980950 37.474951, 126.980948 37.474957, 126.980944 37.474968, 126.980942 37.474974, 126.980940 37.474985, 126.980939 37.474992, 126.980939 37.475003, 126.980939 37.475010, 126.980939 37.475021, 126.980940 37.475027, 126.980942 37.475038, 126.980944 37.475045, 126.980945 37.475049, 126.980948 37.475061, 126.980949 37.475073, 126.980950 37.475086, 126.980948 37.475098, 126.980946 37.475110, 126.980941 37.475122, 126.980936 37.475134, 126.980929 37.475145, 126.980926 37.475150, 126.980920 37.475160, 126.980917 37.475166, 126.980912 37.475176, 126.980910 37.475182, 126.980906 37.475193, 126.980905 37.475200, 126.980903 37.475210, 126.980902 37.475217, 126.980901 37.475228, 126.980901 37.475230, 126.980900 37.475243, 126.980898 37.475256, 126.980893 37.475269, 126.980893 37.475271, 126.980889 37.475282, 126.980888 37.475288, 126.980885 37.475299, 126.980885 37.475306, 126.980884 37.475320, 126.980884 37.475320, 126.980883 37.475330, 126.980880 37.475343, 126.980876 37.475356, 126.980875 37.475359, 126.980871 37.475370, 126.980870 37.475376, 126.980868 37.475387, 126.980867 37.475394, 126.980866 37.475405, 126.980866 37.475408, 126.980865 37.475420, 126.980863 37.475433, 126.980859 37.475445, 126.980859 37.475445, 126.980859 37.475446, 126.980854 37.475459, 126.980847 37.475472, 126.980839 37.475484, 126.980829 37.475495, 126.980818 37.475505, 126.980805 37.475515, 126.980792 37.475523, 126.980777 37.475531, 126.980762 37.475537, 126.980746 37.475541, 126.980729 37.475545, 126.980713 37.475547, 126.980695 37.475548, 126.980678 37.475547, 126.980661 37.475545, 126.980645 37.475542, 126.980629 37.475537, 126.980627 37.475537, 126.980614 37.475533, 126.980606 37.475531, 126.980592 37.475528, 126.980584 37.475527, 126.980571 37.475525, 126.980562 37.475524, 126.980548 37.475524, 126.980540 37.475524, 126.980526 37.475524, 126.980518 37.475525, 126.980504 37.475526, 126.980496 37.475528, 126.980483 37.475530, 126.980475 37.475532, 126.980462 37.475536, 126.980454 37.475538, 126.980441 37.475543, 126.980434 37.475546, 126.980422 37.475552, 126.980415 37.475555, 126.980404 37.475562, 126.980397 37.475566, 126.980387 37.475574, 126.980381 37.475578, 126.980372 37.475586, 126.980367 37.475591, 126.980358 37.475600, 126.980354 37.475606, 126.980346 37.475615, 126.980344 37.475618, 126.980336 37.475629, 126.980326 37.475640, 126.980315 37.475650, 126.980302 37.475659, 126.980289 37.475667, 126.980274 37.475673, 126.980259 37.475679, 126.980244 37.475683, 126.980227 37.475686, 126.980211 37.475688, 126.980194 37.475689, 126.980178 37.475688, 126.980161 37.475686, 126.980145 37.475683, 126.980129 37.475678, 126.980114 37.475673, 126.980100 37.475666, 126.980087 37.475658, 126.980075 37.475649, 126.980064 37.475639, 126.980054 37.475628, 126.980048 37.475621, 126.980040 37.475612, 126.980034 37.475607, 126.980025 37.475599, 126.980019 37.475594, 126.980009 37.475587, 126.980003 37.475582, 126.979991 37.475576, 126.979981 37.475570, 126.979981 37.475570, 126.979973 37.475566, 126.979961 37.475558, 126.979950 37.475549, 126.979940 37.475540, 126.979931 37.475530, 126.979923 37.475519, 126.979917 37.475507, 126.979912 37.475496, 126.979911 37.475494, 126.979906 37.475484, 126.979903 37.475478, 126.979897 37.475468, 126.979894 37.475462, 126.979886 37.475452, 126.979882 37.475447, 126.979874 37.475438, 126.979868 37.475433, 126.979859 37.475424, 126.979853 37.475420, 126.979843 37.475412, 126.979837 37.475408, 126.979826 37.475401, 126.979819 37.475398, 126.979807 37.475392, 126.979800 37.475389, 126.979787 37.475384, 126.979779 37.475381, 126.979766 37.475378, 126.979758 37.475376, 126.979745 37.475373, 126.979737 37.475372, 126.979723 37.475370, 126.979715 37.475369, 126.979701 37.475369, 126.979693 37.475369, 126.979679 37.475369, 126.979671 37.475370, 126.979657 37.475371, 126.979654 37.475372, 126.979637 37.475373, 126.979620 37.475374, 126.979603 37.475373, 126.979585 37.475371, 126.979569 37.475367, 126.979553 37.475362, 126.979537 37.475356, 126.979523 37.475348, 126.979509 37.475340, 126.979497 37.475330, 126.979486 37.475319, 126.979476 37.475308, 126.979468 37.475296, 126.979463 37.475291, 126.979455 37.475282, 126.979450 37.475277, 126.979440 37.475268, 126.979435 37.475264, 126.979424 37.475256, 126.979418 37.475252, 126.979407 37.475245, 126.979400 37.475242, 126.979388 37.475236, 126.979381 37.475233, 126.979368 37.475228, 126.979361 37.475225, 126.979348 37.475222, 126.979340 37.475220, 126.979326 37.475217, 126.979318 37.475216, 126.979304 37.475214, 126.979296 37.475213, 126.979282 37.475213, 126.979274 37.475213, 126.979260 37.475213, 126.979252 37.475214, 126.979238 37.475215, 126.979230 37.475216, 126.979216 37.475219, 126.979208 37.475221, 126.979195 37.475225, 126.979188 37.475227, 126.979175 37.475232, 126.979168 37.475235, 126.979156 37.475241, 126.979149 37.475244, 126.979138 37.475251, 126.979131 37.475255, 126.979121 37.475262, 126.979115 37.475267, 126.979106 37.475275, 126.979100 37.475280, 126.979092 37.475289, 126.979087 37.475295, 126.979080 37.475304, 126.979076 37.475310, 126.979070 37.475320, 126.979067 37.475326, 126.979062 37.475336, 126.979060 37.475343, 126.979056 37.475353, 126.979055 37.475360, 126.979052 37.475371, 126.979052 37.475377, 126.979051 37.475388, 126.979051 37.475395, 126.979051 37.475406, 126.979053 37.475416, 126.979052 37.475416, 126.979053 37.475423, 126.979053 37.475437, 126.979051 37.475450, 126.979048 37.475463, 126.979043 37.475475, 126.979037 37.475488, 126.979029 37.475499, 126.979019 37.475510, 126.979009 37.475520, 126.978997 37.475530, 126.978984 37.475538, 126.978970 37.475545, 126.978955 37.475552, 126.978940 37.475557, 126.978924 37.475560, 126.978908 37.475563, 126.978891 37.475564, 126.978880 37.475564, 126.978880 37.475564, 126.978867 37.475564, 126.978853 37.475565, 126.978845 37.475565, 126.978831 37.475567, 126.978828 37.475567, 126.978813 37.475569, 126.978799 37.475570, 126.978784 37.475570, 126.978775 37.475569, 126.978775 37.475569, 126.978762 37.475568, 126.978749 37.475567, 126.978740 37.475567, 126.978726 37.475567, 126.978718 37.475568, 126.978710 37.475569, 126.978693 37.475570, 126.978677 37.475570, 126.978660 37.475569, 126.978645 37.475567, 126.978637 37.475566, 126.978623 37.475566, 126.978614 37.475566, 126.978601 37.475566, 126.978592 37.475567, 126.978579 37.475568, 126.978570 37.475570, 126.978557 37.475572, 126.978549 37.475574, 126.978536 37.475578, 126.978528 37.475580, 126.978516 37.475585, 126.978508 37.475588, 126.978496 37.475594, 126.978489 37.475597, 126.978478 37.475604, 126.978472 37.475608, 126.978461 37.475615, 126.978455 37.475620, 126.978446 37.475628, 126.978441 37.475633, 126.978432 37.475642, 126.978428 37.475648, 126.978421 37.475657, 126.978417 37.475663, 126.978411 37.475673, 126.978407 37.475679, 126.978403 37.475689, 126.978400 37.475696, 126.978396 37.475710, 126.978396 37.475710, 126.978393 37.475717, 126.978388 37.475729, 126.978380 37.475741, 126.978372 37.475752, 126.978362 37.475763, 126.978351 37.475773, 126.978338 37.475782, 126.978325 37.475789, 126.978310 37.475796, 126.978295 37.475802, 126.978280 37.475806, 126.978263 37.475809, 126.978247 37.475811, 126.978230 37.475812, 126.978214 37.475811, 126.978197 37.475809, 126.978181 37.475806, 126.978165 37.475801, 126.978150 37.475796, 126.978136 37.475789, 126.978123 37.475781, 126.978111 37.475772, 126.978100 37.475762, 126.978090 37.475751, 126.978081 37.475740, 126.978074 37.475728, 126.978074 37.475727, 126.978068 37.475717, 126.978064 37.475711, 126.978057 37.475702, 126.978052 37.475696, 126.978044 37.475687, 126.978039 37.475682, 126.978030 37.475674, 126.978024 37.475669, 126.978014 37.475662, 126.978007 37.475657, 126.977996 37.475651, 126.977989 37.475647, 126.977977 37.475641, 126.977970 37.475638, 126.977958 37.475633, 126.977950 37.475631, 126.977937 37.475627, 126.977929 37.475625, 126.977916 37.475622, 126.977907 37.475621, 126.977894 37.475619, 126.977885 37.475619, 126.977872 37.475618, 126.977863 37.475618, 126.977849 37.475618, 126.977841 37.475619, 126.977827 37.475621, 126.977819 37.475622, 126.977806 37.475625, 126.977798 37.475626, 126.977787 37.475629))'),
  ('yj-sadang1', '사당1동먹자골목', 'SM', '{11590620}', 'borrowed', 'sadang', 'POLYGON ((126.981180 37.479026, 126.981735 37.479017, 126.981735 37.479018, 126.981775 37.479018, 126.981754 37.478631, 126.981738 37.478345, 126.981737 37.478337, 126.981721 37.478038, 126.981693 37.477540, 126.981691 37.477472, 126.981685 37.477339, 126.981684 37.477287, 126.981618 37.477286, 126.981294 37.477284, 126.980983 37.477296, 126.980875 37.477298, 126.980774 37.477300, 126.980762 37.477300, 126.980666 37.477305, 126.980553 37.477311, 126.980169 37.477322, 126.980016 37.477315, 126.980030 37.477408, 126.980041 37.477629, 126.980043 37.477657, 126.979552 37.477791, 126.979503 37.477801, 126.979456 37.477811, 126.979247 37.477867, 126.979198 37.477880, 126.979140 37.477894, 126.978942 37.477961, 126.979004 37.478032, 126.979351 37.478534, 126.979426 37.478608, 126.979496 37.478678, 126.979690 37.478855, 126.979903 37.478994, 126.979963 37.479044, 126.980021 37.479093, 126.980308 37.479295, 126.980363 37.479363, 126.980398 37.479422, 126.980437 37.479485, 126.980504 37.479598, 126.980529 37.479636, 126.980561 37.479688, 126.980620 37.479758, 126.980760 37.479829, 126.980756 37.479719, 126.980745 37.479399, 126.980745 37.479356, 126.980745 37.479309, 126.980739 37.479120, 126.980735 37.479052, 126.980739 37.479049, 126.980770 37.479035, 126.981027 37.479032, 126.981093 37.479029, 126.981180 37.479026))'),
  ('yj-serosu', '세로수길', 'SR', '{11680510}', 'borrowed', 'garosu', 'MULTIPOLYGON (((127.020104 37.517420, 127.020112 37.517430, 127.020120 37.517440, 127.020126 37.517451, 127.020127 37.517454, 127.020133 37.517464, 127.020137 37.517469, 127.020144 37.517479, 127.020149 37.517484, 127.020157 37.517493, 127.020162 37.517499, 127.020171 37.517507, 127.020177 37.517511, 127.020188 37.517519, 127.020194 37.517523, 127.020205 37.517530, 127.020212 37.517534, 127.020224 37.517539, 127.020231 37.517542, 127.020244 37.517547, 127.020251 37.517550, 127.020264 37.517554, 127.020272 37.517555, 127.020286 37.517558, 127.020294 37.517560, 127.020308 37.517561, 127.020316 37.517562, 127.020330 37.517563, 127.020338 37.517563, 127.020344 37.517562, 127.020359 37.517562, 127.020374 37.517563, 127.020388 37.517566, 127.020403 37.517569, 127.020417 37.517573, 127.020417 37.517573, 127.020430 37.517577, 127.020438 37.517579, 127.020439 37.517579, 127.020454 37.517582, 127.020468 37.517587, 127.020481 37.517592, 127.020494 37.517599, 127.020506 37.517606, 127.020509 37.517608, 127.020520 37.517614, 127.020527 37.517618, 127.020539 37.517624, 127.020546 37.517627, 127.020558 37.517632, 127.020566 37.517634, 127.020579 37.517638, 127.020587 37.517640, 127.020591 37.517641, 127.020609 37.517645, 127.020626 37.517651, 127.020642 37.517659, 127.020657 37.517668, 127.020660 37.517670, 127.020671 37.517676, 127.020678 37.517680, 127.020690 37.517686, 127.020698 37.517689, 127.020710 37.517694, 127.020718 37.517696, 127.020731 37.517700, 127.020743 37.517703, 127.020743 37.517703, 127.020756 37.517707, 127.020774 37.517713, 127.020790 37.517720, 127.020805 37.517729, 127.020811 37.517733, 127.020822 37.517739, 127.020829 37.517743, 127.020840 37.517749, 127.020848 37.517752, 127.020860 37.517757, 127.020868 37.517759, 127.020881 37.517763, 127.020882 37.517763, 127.020900 37.517769, 127.020917 37.517776, 127.020934 37.517784, 127.020946 37.517792, 127.020953 37.517796, 127.020965 37.517801, 127.020972 37.517805, 127.020985 37.517809, 127.020993 37.517812, 127.021006 37.517816, 127.021014 37.517818, 127.021020 37.517819, 127.021038 37.517823, 127.021055 37.517829, 127.021071 37.517837, 127.021086 37.517846, 127.021090 37.517848, 127.021101 37.517855, 127.021108 37.517859, 127.021120 37.517864, 127.021127 37.517867, 127.021140 37.517872, 127.021147 37.517875, 127.021161 37.517879, 127.021168 37.517881, 127.021182 37.517883, 127.021190 37.517885, 127.021204 37.517886, 127.021212 37.517887, 127.021226 37.517888, 127.021234 37.517888, 127.021248 37.517887, 127.021256 37.517886, 127.021270 37.517885, 127.021278 37.517884, 127.021292 37.517881, 127.021295 37.517880, 127.021312 37.517877, 127.021329 37.517875, 127.021346 37.517875, 127.021363 37.517876, 127.021380 37.517878, 127.021397 37.517881, 127.021413 37.517886, 127.021428 37.517893, 127.021443 37.517900, 127.021456 37.517909, 127.021468 37.517918, 127.021479 37.517929, 127.021489 37.517940, 127.021497 37.517952, 127.021504 37.517965, 127.021508 37.517976, 127.021511 37.517982, 127.021517 37.517992, 127.021521 37.517998, 127.021528 37.518007, 127.021533 37.518013, 127.021541 37.518022, 127.021546 37.518027, 127.021556 37.518035, 127.021561 37.518040, 127.021572 37.518047, 127.021578 37.518051, 127.021589 37.518058, 127.021596 37.518062, 127.021608 37.518067, 127.021615 37.518071, 127.021628 37.518075, 127.021635 37.518078, 127.021648 37.518082, 127.021656 37.518084, 127.021658 37.518084, 127.021674 37.518088, 127.021690 37.518093, 127.021705 37.518100, 127.021718 37.518107, 127.021734 37.518116, 127.021740 37.518120, 127.021752 37.518125, 127.021759 37.518129, 127.021772 37.518133, 127.021780 37.518136, 127.021793 37.518140, 127.021801 37.518142, 127.021810 37.518144, 127.021828 37.518148, 127.021845 37.518154, 127.021861 37.518162, 127.021876 37.518170, 127.021885 37.518177, 127.021896 37.518183, 127.021903 37.518187, 127.021915 37.518193, 127.021922 37.518196, 127.021935 37.518201, 127.021943 37.518203, 127.021956 37.518207, 127.021964 37.518209, 127.021979 37.518212, 127.021995 37.518216, 127.022010 37.518221, 127.022025 37.518227, 127.022039 37.518235, 127.022051 37.518243, 127.022055 37.518246, 127.022062 37.518250, 127.022073 37.518257, 127.022080 37.518261, 127.022092 37.518266, 127.022099 37.518270, 127.022111 37.518274, 127.022119 37.518277, 127.022132 37.518281, 127.022140 37.518283, 127.022154 37.518285, 127.022162 37.518287, 127.022175 37.518288, 127.022184 37.518289, 127.022198 37.518290, 127.022206 37.518290, 127.022220 37.518289, 127.022228 37.518289, 127.022242 37.518287, 127.022250 37.518286, 127.022263 37.518283, 127.022271 37.518281, 127.022284 37.518278, 127.022292 37.518275, 127.022305 37.518270, 127.022306 37.518270, 127.022321 37.518264, 127.022336 37.518260, 127.022353 37.518257, 127.022369 37.518255, 127.022386 37.518254, 127.022402 37.518255, 127.022419 37.518257, 127.022435 37.518260, 127.022451 37.518265, 127.022466 37.518271, 127.022480 37.518278, 127.022493 37.518286, 127.022505 37.518295, 127.022517 37.518304, 127.022526 37.518315, 127.022535 37.518327, 127.022542 37.518339, 127.022547 37.518351, 127.022551 37.518364, 127.022554 37.518377, 127.022555 37.518390, 127.022554 37.518404, 127.022552 37.518414, 127.022552 37.518425, 127.022552 37.518431, 127.022552 37.518442, 127.022553 37.518449, 127.022555 37.518460, 127.022556 37.518466, 127.022560 37.518477, 127.022562 37.518483, 127.022567 37.518494, 127.022570 37.518500, 127.022576 37.518510, 127.022580 37.518516, 127.022587 37.518525, 127.022591 37.518531, 127.022600 37.518540, 127.022605 37.518545, 127.022614 37.518553, 127.022620 37.518558, 127.022630 37.518565, 127.022637 37.518570, 127.022648 37.518576, 127.022655 37.518580, 127.022666 37.518586, 127.022674 37.518589, 127.022686 37.518594, 127.022694 37.518596, 127.022707 37.518600, 127.022715 37.518602, 127.022728 37.518605, 127.022736 37.518606, 127.022750 37.518608, 127.022758 37.518608, 127.022772 37.518609, 127.022781 37.518609, 127.022795 37.518609, 127.022803 37.518608, 127.022817 37.518606, 127.022825 37.518605, 127.022838 37.518602, 127.022846 37.518601, 127.022859 37.518597, 127.022867 37.518594, 127.022880 37.518590, 127.022887 37.518587, 127.022899 37.518581, 127.022906 37.518577, 127.022917 37.518571, 127.022923 37.518567, 127.022934 37.518559, 127.022940 37.518555, 127.022949 37.518546, 127.022954 37.518541, 127.022963 37.518532, 127.022967 37.518527, 127.022975 37.518517, 127.022978 37.518512, 127.022984 37.518502, 127.022988 37.518496, 127.022992 37.518485, 127.022995 37.518479, 127.022998 37.518468, 127.023000 37.518462, 127.023002 37.518451, 127.023002 37.518451, 127.023005 37.518437, 127.023009 37.518425, 127.023014 37.518412, 127.023022 37.518400, 127.023030 37.518389, 127.023040 37.518378, 127.023052 37.518368, 127.023064 37.518360, 127.023077 37.518352, 127.023092 37.518345, 127.023101 37.518341, 127.023113 37.518335, 127.023120 37.518332, 127.023131 37.518325, 127.023138 37.518321, 127.023148 37.518314, 127.023154 37.518309, 127.023163 37.518301, 127.023169 37.518296, 127.023177 37.518287, 127.023182 37.518281, 127.023189 37.518272, 127.023193 37.518266, 127.023199 37.518256, 127.023202 37.518250, 127.023207 37.518240, 127.023209 37.518233, 127.023213 37.518222, 127.023214 37.518216, 127.023217 37.518205, 127.023217 37.518198, 127.023218 37.518187, 127.023218 37.518181, 127.023218 37.518170, 127.023217 37.518163, 127.023215 37.518152, 127.023213 37.518146, 127.023210 37.518135, 127.023208 37.518129, 127.023203 37.518118, 127.023200 37.518112, 127.023194 37.518102, 127.023190 37.518096, 127.023183 37.518087, 127.023178 37.518081, 127.023170 37.518072, 127.023165 37.518067, 127.023156 37.518059, 127.023150 37.518054, 127.023140 37.518047, 127.023130 37.518040, 127.023130 37.518040, 127.023120 37.518034, 127.023107 37.518023, 127.023096 37.518011, 127.023086 37.517998, 127.023082 37.517992, 127.023075 37.517983, 127.023071 37.517977, 127.023062 37.517968, 127.023057 37.517963, 127.023048 37.517955, 127.023042 37.517950, 127.023032 37.517943, 127.023025 37.517939, 127.023014 37.517932, 127.023007 37.517928, 127.022996 37.517923, 127.022988 37.517919, 127.022976 37.517915, 127.022968 37.517912, 127.022955 37.517908, 127.022946 37.517906, 127.022928 37.517901, 127.022910 37.517894, 127.022894 37.517885, 127.022883 37.517878, 127.022876 37.517875, 127.022864 37.517869, 127.022857 37.517866, 127.022844 37.517861, 127.022837 37.517858, 127.022824 37.517855, 127.022816 37.517853, 127.022802 37.517850, 127.022794 37.517849, 127.022780 37.517847, 127.022772 37.517846, 127.022758 37.517846, 127.022750 37.517846, 127.022736 37.517846, 127.022728 37.517847, 127.022714 37.517848, 127.022706 37.517849, 127.022692 37.517852, 127.022684 37.517854, 127.022671 37.517858, 127.022664 37.517860, 127.022651 37.517865, 127.022644 37.517868, 127.022632 37.517874, 127.022625 37.517877, 127.022613 37.517884, 127.022608 37.517888, 127.022594 37.517895, 127.022580 37.517902, 127.022565 37.517908, 127.022549 37.517912, 127.022533 37.517915, 127.022516 37.517917, 127.022500 37.517918, 127.022483 37.517917, 127.022467 37.517915, 127.022451 37.517912, 127.022435 37.517907, 127.022420 37.517902, 127.022406 37.517895, 127.022392 37.517887, 127.022380 37.517878, 127.022369 37.517868, 127.022359 37.517857, 127.022351 37.517846, 127.022344 37.517834, 127.022338 37.517821, 127.022334 37.517808, 127.022332 37.517795, 127.022331 37.517782, 127.022331 37.517782, 127.022330 37.517770, 127.022330 37.517764, 127.022328 37.517753, 127.022326 37.517746, 127.022323 37.517736, 127.022320 37.517729, 127.022316 37.517719, 127.022313 37.517713, 127.022307 37.517703, 127.022303 37.517697, 127.022296 37.517687, 127.022291 37.517682, 127.022283 37.517673, 127.022278 37.517668, 127.022268 37.517660, 127.022263 37.517655, 127.022252 37.517647, 127.022246 37.517643, 127.022235 37.517637, 127.022228 37.517633, 127.022216 37.517627, 127.022209 37.517624, 127.022196 37.517619, 127.022189 37.517617, 127.022175 37.517613, 127.022168 37.517611, 127.022154 37.517608, 127.022146 37.517607, 127.022132 37.517605, 127.022124 37.517604, 127.022110 37.517604, 127.022104 37.517604, 127.022088 37.517603, 127.022072 37.517601, 127.022057 37.517598, 127.022042 37.517594, 127.022028 37.517589, 127.022014 37.517583, 127.022001 37.517576, 127.021989 37.517567, 127.021978 37.517558, 127.021968 37.517549, 127.021960 37.517539, 127.021954 37.517534, 127.021945 37.517526, 127.021939 37.517521, 127.021929 37.517514, 127.021923 37.517510, 127.021911 37.517503, 127.021905 37.517499, 127.021893 37.517494, 127.021885 37.517490, 127.021873 37.517486, 127.021861 37.517482, 127.021861 37.517482, 127.021850 37.517478, 127.021833 37.517470, 127.021833 37.517470, 127.021820 37.517464, 127.021813 37.517460, 127.021800 37.517456, 127.021793 37.517453, 127.021780 37.517449, 127.021768 37.517446, 127.021768 37.517446, 127.021761 37.517445, 127.021747 37.517440, 127.021733 37.517435, 127.021721 37.517428, 127.021713 37.517424, 127.021713 37.517424, 127.021699 37.517415, 127.021692 37.517412, 127.021680 37.517406, 127.021673 37.517403, 127.021660 37.517398, 127.021653 37.517395, 127.021639 37.517392, 127.021628 37.517389, 127.021628 37.517389, 127.021618 37.517386, 127.021604 37.517382, 127.021591 37.517376, 127.021578 37.517370, 127.021566 37.517363, 127.021565 37.517362, 127.021554 37.517355, 127.021547 37.517352, 127.021535 37.517346, 127.021528 37.517343, 127.021515 37.517338, 127.021508 37.517336, 127.021495 37.517332, 127.021487 37.517330, 127.021473 37.517327, 127.021465 37.517326, 127.021451 37.517324, 127.021443 37.517323, 127.021429 37.517323, 127.021421 37.517323, 127.021407 37.517323, 127.021399 37.517324, 127.021385 37.517325, 127.021373 37.517327, 127.021373 37.517327, 127.021362 37.517329, 127.021345 37.517330, 127.021328 37.517330, 127.021312 37.517329, 127.021295 37.517326, 127.021280 37.517322, 127.021264 37.517317, 127.021250 37.517311, 127.021236 37.517303, 127.021223 37.517295, 127.021211 37.517285, 127.021201 37.517275, 127.021192 37.517264, 127.021184 37.517252, 127.021181 37.517248, 127.021177 37.517242, 127.021170 37.517233, 127.021166 37.517227, 127.021157 37.517218, 127.021152 37.517213, 127.021143 37.517205, 127.021137 37.517200, 127.021127 37.517193, 127.021120 37.517188, 127.021109 37.517182, 127.021102 37.517178, 127.021091 37.517172, 127.021083 37.517169, 127.021071 37.517164, 127.021063 37.517162, 127.021050 37.517158, 127.021042 37.517156, 127.021029 37.517153, 127.021021 37.517152, 127.021005 37.517150, 127.020989 37.517148, 127.020974 37.517144, 127.020959 37.517139, 127.020945 37.517133, 127.020932 37.517127, 127.020919 37.517119, 127.020908 37.517110, 127.020897 37.517101, 127.020888 37.517090, 127.020880 37.517080, 127.020874 37.517071, 127.020867 37.517061, 127.020863 37.517056, 127.020854 37.517047, 127.020849 37.517041, 127.020840 37.517033, 127.020834 37.517029, 127.020824 37.517021, 127.020817 37.517017, 127.020806 37.517010, 127.020799 37.517007, 127.020788 37.517001, 127.020780 37.516998, 127.020768 37.516993, 127.020760 37.516990, 127.020747 37.516986, 127.020739 37.516985, 127.020726 37.516982, 127.020717 37.516980, 127.020704 37.516979, 127.020695 37.516978, 127.020682 37.516978, 127.020673 37.516977, 127.020659 37.516978, 127.020651 37.516979, 127.020637 37.516980, 127.020629 37.516981, 127.020616 37.516984, 127.020608 37.516986, 127.020595 37.516990, 127.020587 37.516992, 127.020574 37.516997, 127.020567 37.517000, 127.020555 37.517006, 127.020548 37.517009, 127.020537 37.517016, 127.020530 37.517020, 127.020520 37.517027, 127.020514 37.517032, 127.020505 37.517040, 127.020500 37.517045, 127.020496 37.517049, 127.020485 37.517059, 127.020473 37.517069, 127.020460 37.517077, 127.020446 37.517084, 127.020432 37.517091, 127.020416 37.517096, 127.020400 37.517099, 127.020384 37.517102, 127.020367 37.517103, 127.020351 37.517103, 127.020334 37.517102, 127.020318 37.517099, 127.020307 37.517096, 127.020307 37.517096, 127.020295 37.517094, 127.020281 37.517091, 127.020273 37.517089, 127.020260 37.517088, 127.020251 37.517087, 127.020237 37.517087, 127.020229 37.517086, 127.020215 37.517087, 127.020207 37.517088, 127.020193 37.517089, 127.020185 37.517090, 127.020172 37.517093, 127.020164 37.517095, 127.020151 37.517099, 127.020143 37.517101, 127.020130 37.517106, 127.020123 37.517109, 127.020111 37.517115, 127.020104 37.517118, 127.020093 37.517125, 127.020086 37.517129, 127.020076 37.517136, 127.020070 37.517141, 127.020061 37.517149, 127.020055 37.517154, 127.020047 37.517163, 127.020042 37.517169, 127.020035 37.517178, 127.020031 37.517184, 127.020025 37.517194, 127.020022 37.517200, 127.020017 37.517210, 127.020015 37.517217, 127.020011 37.517227, 127.020010 37.517234, 127.020008 37.517245, 127.020007 37.517251, 127.020006 37.517262, 127.020006 37.517269, 127.020007 37.517280, 127.020007 37.517287, 127.020009 37.517298, 127.020011 37.517304, 127.020014 37.517315, 127.020017 37.517321, 127.020021 37.517332, 127.020024 37.517338, 127.020030 37.517348, 127.020034 37.517354, 127.020041 37.517363, 127.020046 37.517369, 127.020054 37.517378, 127.020059 37.517383, 127.020069 37.517391, 127.020074 37.517396, 127.020083 37.517402, 127.020094 37.517411, 127.020104 37.517420)), ((127.024064 37.518758, 127.024064 37.518771, 127.024062 37.518784, 127.024059 37.518797, 127.024054 37.518810, 127.024048 37.518822, 127.024040 37.518834, 127.024031 37.518846, 127.024027 37.518852, 127.024021 37.518862, 127.024018 37.518868, 127.024013 37.518878, 127.024010 37.518884, 127.024007 37.518895, 127.024005 37.518902, 127.024003 37.518912, 127.024002 37.518919, 127.024002 37.518930, 127.024001 37.518937, 127.024002 37.518948, 127.024003 37.518954, 127.024005 37.518965, 127.024006 37.518972, 127.024010 37.518983, 127.024012 37.518989, 127.024017 37.518999, 127.024020 37.519005, 127.024026 37.519016, 127.024030 37.519021, 127.024037 37.519031, 127.024041 37.519036, 127.024049 37.519045, 127.024055 37.519050, 127.024064 37.519059, 127.024070 37.519063, 127.024080 37.519071, 127.024086 37.519075, 127.024098 37.519082, 127.024104 37.519085, 127.024116 37.519091, 127.024124 37.519094, 127.024136 37.519099, 127.024144 37.519102, 127.024157 37.519105, 127.024165 37.519107, 127.024178 37.519110, 127.024186 37.519111, 127.024194 37.519112, 127.024210 37.519115, 127.024226 37.519119, 127.024241 37.519124, 127.024256 37.519130, 127.024264 37.519132, 127.024277 37.519136, 127.024285 37.519138, 127.024298 37.519141, 127.024307 37.519142, 127.024313 37.519143, 127.024329 37.519146, 127.024345 37.519150, 127.024361 37.519155, 127.024375 37.519161, 127.024389 37.519168, 127.024402 37.519176, 127.024409 37.519180, 127.024421 37.519185, 127.024428 37.519189, 127.024440 37.519193, 127.024448 37.519196, 127.024461 37.519200, 127.024469 37.519202, 127.024482 37.519204, 127.024492 37.519206, 127.024509 37.519209, 127.024526 37.519215, 127.024542 37.519221, 127.024557 37.519229, 127.024571 37.519238, 127.024584 37.519248, 127.024585 37.519249, 127.024591 37.519254, 127.024601 37.519262, 127.024608 37.519266, 127.024619 37.519272, 127.024626 37.519276, 127.024638 37.519282, 127.024645 37.519285, 127.024658 37.519290, 127.024665 37.519292, 127.024678 37.519296, 127.024686 37.519298, 127.024700 37.519301, 127.024708 37.519302, 127.024722 37.519304, 127.024730 37.519304, 127.024744 37.519305, 127.024752 37.519305, 127.024766 37.519305, 127.024774 37.519304, 127.024788 37.519302, 127.024796 37.519301, 127.024810 37.519299, 127.024818 37.519297, 127.024831 37.519293, 127.024838 37.519290, 127.024851 37.519286, 127.024858 37.519283, 127.024870 37.519277, 127.024877 37.519273, 127.024888 37.519267, 127.024895 37.519263, 127.024905 37.519255, 127.024911 37.519251, 127.024920 37.519242, 127.024926 37.519237, 127.024934 37.519229, 127.024939 37.519223, 127.024946 37.519214, 127.024950 37.519208, 127.024956 37.519198, 127.024959 37.519192, 127.024964 37.519181, 127.024966 37.519175, 127.024970 37.519164, 127.024971 37.519158, 127.024974 37.519147, 127.024974 37.519140, 127.024975 37.519129, 127.024975 37.519123, 127.024976 37.519111, 127.024978 37.519099, 127.024982 37.519087, 127.024986 37.519076, 127.024992 37.519064, 127.025000 37.519054, 127.025005 37.519047, 127.025009 37.519041, 127.025015 37.519031, 127.025018 37.519025, 127.025023 37.519015, 127.025025 37.519008, 127.025029 37.518998, 127.025030 37.518991, 127.025033 37.518980, 127.025033 37.518974, 127.025034 37.518962, 127.025034 37.518956, 127.025034 37.518945, 127.025033 37.518938, 127.025031 37.518927, 127.025029 37.518921, 127.025026 37.518910, 127.025024 37.518904, 127.025019 37.518893, 127.025016 37.518887, 127.025010 37.518877, 127.025006 37.518871, 127.024999 37.518862, 127.024994 37.518856, 127.024986 37.518847, 127.024981 37.518842, 127.024972 37.518834, 127.024966 37.518829, 127.024956 37.518822, 127.024949 37.518817, 127.024938 37.518811, 127.024931 37.518807, 127.024919 37.518801, 127.024912 37.518798, 127.024897 37.518793, 127.024883 37.518786, 127.024869 37.518779, 127.024856 37.518771, 127.024845 37.518761, 127.024844 37.518761, 127.024838 37.518756, 127.024828 37.518748, 127.024821 37.518744, 127.024810 37.518738, 127.024803 37.518734, 127.024792 37.518728, 127.024784 37.518725, 127.024772 37.518720, 127.024764 37.518718, 127.024751 37.518714, 127.024743 37.518712, 127.024726 37.518708, 127.024726 37.518708, 127.024717 37.518707, 127.024702 37.518702, 127.024687 37.518696, 127.024672 37.518689, 127.024659 37.518681, 127.024647 37.518672, 127.024636 37.518663, 127.024630 37.518657, 127.024621 37.518649, 127.024615 37.518644, 127.024605 37.518637, 127.024599 37.518633, 127.024587 37.518626, 127.024581 37.518622, 127.024569 37.518617, 127.024561 37.518613, 127.024549 37.518609, 127.024541 37.518606, 127.024528 37.518602, 127.024516 37.518599, 127.024500 37.518595, 127.024485 37.518589, 127.024471 37.518582, 127.024458 37.518574, 127.024445 37.518565, 127.024436 37.518558, 127.024426 37.518550, 127.024420 37.518546, 127.024408 37.518539, 127.024402 37.518536, 127.024390 37.518530, 127.024382 37.518527, 127.024370 37.518522, 127.024362 37.518519, 127.024349 37.518516, 127.024341 37.518514, 127.024328 37.518511, 127.024320 37.518510, 127.024306 37.518508, 127.024298 37.518507, 127.024284 37.518507, 127.024275 37.518507, 127.024262 37.518507, 127.024253 37.518508, 127.024240 37.518509, 127.024231 37.518511, 127.024218 37.518513, 127.024210 37.518515, 127.024197 37.518519, 127.024189 37.518521, 127.024177 37.518526, 127.024169 37.518529, 127.024157 37.518535, 127.024150 37.518538, 127.024139 37.518545, 127.024133 37.518549, 127.024122 37.518556, 127.024116 37.518561, 127.024107 37.518569, 127.024102 37.518574, 127.024093 37.518583, 127.024089 37.518589, 127.024082 37.518598, 127.024078 37.518604, 127.024072 37.518614, 127.024068 37.518620, 127.024064 37.518630, 127.024061 37.518637, 127.024058 37.518647, 127.024056 37.518654, 127.024054 37.518665, 127.024053 37.518672, 127.024052 37.518683, 127.024052 37.518689, 127.024053 37.518700, 127.024054 37.518707, 127.024056 37.518718, 127.024057 37.518724, 127.024059 37.518732, 127.024063 37.518745, 127.024064 37.518758)))'),
  ('yj-changdong-st', '창동역상점가', 'CS', '{11320514}', 'borrowed', 'changdong', 'POLYGON ((127.049138 37.652457, 127.049121 37.652452, 127.048960 37.652415, 127.048789 37.652370, 127.048899 37.652112, 127.049010 37.651865, 127.048283 37.651694, 127.048050 37.652209, 127.047991 37.652339, 127.047974 37.652377, 127.047997 37.652383, 127.047966 37.652454, 127.047942 37.652448, 127.047925 37.652487, 127.047905 37.652529, 127.047905 37.652530, 127.047854 37.652643, 127.047797 37.652769, 127.047694 37.652997, 127.047694 37.652997, 127.048535 37.653211, 127.048876 37.653342, 127.048892 37.653348, 127.048874 37.653398, 127.048855 37.653452, 127.048842 37.653488, 127.048988 37.653521, 127.048999 37.653524, 127.049185 37.653568, 127.049402 37.653620, 127.049601 37.653667, 127.049818 37.653719, 127.049992 37.653760, 127.050056 37.653776, 127.050203 37.653811, 127.050600 37.653905, 127.050615 37.653866, 127.050696 37.653651, 127.050733 37.653553, 127.050770 37.653449, 127.050774 37.653439, 127.050818 37.653314, 127.050869 37.653173, 127.050901 37.653084, 127.050902 37.653080, 127.050920 37.653033, 127.050954 37.652948, 127.050974 37.652891, 127.050976 37.652885, 127.050874 37.652854, 127.050851 37.652846, 127.050575 37.652787, 127.050429 37.652754, 127.049788 37.652602, 127.049473 37.652532, 127.049152 37.652459, 127.049138 37.652457))'),
  ('yj-sangbong', '상봉먹자골목', 'SB', '{11260590}', 'pattern', null, 'POLYGON ((127.087083 37.593311, 127.087098 37.593318, 127.087113 37.593327, 127.087126 37.593337, 127.087137 37.593348, 127.087147 37.593359, 127.087156 37.593372, 127.087163 37.593385, 127.087163 37.593386, 127.087166 37.593392, 127.087172 37.593402, 127.087176 37.593408, 127.087183 37.593417, 127.087188 37.593423, 127.087189 37.593425, 127.087199 37.593436, 127.087207 37.593448, 127.087213 37.593461, 127.087218 37.593474, 127.087221 37.593487, 127.087222 37.593501, 127.087222 37.593514, 127.087220 37.593528, 127.087216 37.593541, 127.087211 37.593554, 127.087204 37.593567, 127.087195 37.593578, 127.087185 37.593589, 127.087174 37.593600, 127.087161 37.593609, 127.087148 37.593617, 127.087133 37.593624, 127.087118 37.593630, 127.087102 37.593634, 127.087085 37.593638, 127.087075 37.593639, 127.087061 37.593642, 127.087053 37.593644, 127.087040 37.593647, 127.087033 37.593650, 127.087020 37.593655, 127.087013 37.593658, 127.087001 37.593663, 127.086994 37.593667, 127.086983 37.593674, 127.086976 37.593678, 127.086966 37.593685, 127.086960 37.593690, 127.086951 37.593698, 127.086945 37.593703, 127.086937 37.593712, 127.086932 37.593717, 127.086925 37.593727, 127.086921 37.593733, 127.086915 37.593743, 127.086912 37.593749, 127.086907 37.593759, 127.086905 37.593765, 127.086901 37.593776, 127.086900 37.593783, 127.086897 37.593794, 127.086897 37.593800, 127.086896 37.593811, 127.086896 37.593818, 127.086896 37.593829, 127.086897 37.593836, 127.086899 37.593846, 127.086901 37.593853, 127.086904 37.593864, 127.086907 37.593870, 127.086911 37.593880, 127.086914 37.593887, 127.086920 37.593897, 127.086924 37.593902, 127.086931 37.593912, 127.086936 37.593918, 127.086944 37.593926, 127.086949 37.593932, 127.086959 37.593940, 127.086964 37.593944, 127.086975 37.593952, 127.086981 37.593956, 127.086992 37.593963, 127.086999 37.593967, 127.087011 37.593972, 127.087018 37.593975, 127.087031 37.593980, 127.087039 37.593983, 127.087052 37.593986, 127.087060 37.593988, 127.087073 37.593991, 127.087081 37.593992, 127.087095 37.593994, 127.087103 37.593995, 127.087117 37.593995, 127.087125 37.593995, 127.087139 37.593995, 127.087152 37.593994, 127.087152 37.593994, 127.087161 37.593993, 127.087177 37.593993, 127.087192 37.593994, 127.087208 37.593997, 127.087223 37.594000, 127.087238 37.594005, 127.087252 37.594010, 127.087266 37.594017, 127.087278 37.594025, 127.087288 37.594031, 127.087299 37.594038, 127.087306 37.594041, 127.087312 37.594044, 127.087326 37.594052, 127.087340 37.594061, 127.087352 37.594072, 127.087363 37.594083, 127.087373 37.594095, 127.087380 37.594108, 127.087386 37.594121, 127.087387 37.594124, 127.087392 37.594134, 127.087395 37.594140, 127.087401 37.594150, 127.087405 37.594156, 127.087412 37.594166, 127.087417 37.594171, 127.087425 37.594180, 127.087430 37.594185, 127.087439 37.594193, 127.087445 37.594198, 127.087456 37.594205, 127.087462 37.594210, 127.087473 37.594216, 127.087480 37.594220, 127.087495 37.594227, 127.087495 37.594228, 127.087506 37.594232, 127.087519 37.594240, 127.087531 37.594249, 127.087542 37.594259, 127.087552 37.594270, 127.087554 37.594272, 127.087562 37.594280, 127.087567 37.594286, 127.087576 37.594294, 127.087582 37.594299, 127.087593 37.594306, 127.087600 37.594311, 127.087613 37.594320, 127.087624 37.594330, 127.087634 37.594341, 127.087642 37.594352, 127.087645 37.594357, 127.087652 37.594366, 127.087657 37.594372, 127.087665 37.594380, 127.087670 37.594386, 127.087676 37.594391, 127.087688 37.594402, 127.087698 37.594415, 127.087706 37.594428, 127.087713 37.594442, 127.087714 37.594448, 127.087719 37.594458, 127.087722 37.594464, 127.087728 37.594474, 127.087732 37.594480, 127.087739 37.594490, 127.087744 37.594495, 127.087752 37.594504, 127.087757 37.594509, 127.087766 37.594517, 127.087772 37.594522, 127.087783 37.594529, 127.087789 37.594534, 127.087803 37.594542, 127.087816 37.594551, 127.087828 37.594560, 127.087839 37.594570, 127.087848 37.594582, 127.087856 37.594593, 127.087862 37.594606, 127.087867 37.594618, 127.087868 37.594624, 127.087871 37.594630, 127.087875 37.594640, 127.087878 37.594646, 127.087884 37.594656, 127.087888 37.594662, 127.087895 37.594672, 127.087900 37.594677, 127.087908 37.594686, 127.087913 37.594691, 127.087923 37.594700, 127.087929 37.594704, 127.087939 37.594712, 127.087945 37.594716, 127.087956 37.594723, 127.087963 37.594726, 127.087975 37.594732, 127.087982 37.594735, 127.087995 37.594740, 127.088003 37.594743, 127.088016 37.594746, 127.088016 37.594746, 127.088033 37.594751, 127.088049 37.594758, 127.088065 37.594765, 127.088079 37.594774, 127.088092 37.594785, 127.088103 37.594796, 127.088111 37.594804, 127.088116 37.594809, 127.088126 37.594818, 127.088131 37.594822, 127.088134 37.594824, 127.088145 37.594833, 127.088156 37.594844, 127.088165 37.594855, 127.088171 37.594863, 127.088176 37.594868, 127.088184 37.594877, 127.088189 37.594882, 127.088197 37.594889, 127.088207 37.594899, 127.088216 37.594910, 127.088224 37.594921, 127.088230 37.594933, 127.088235 37.594945, 127.088239 37.594958, 127.088240 37.594971, 127.088241 37.594984, 127.088240 37.594996, 127.088237 37.595009, 127.088233 37.595021, 127.088227 37.595033, 127.088220 37.595045, 127.088211 37.595056, 127.088202 37.595066, 127.088196 37.595071, 127.088188 37.595080, 127.088183 37.595086, 127.088176 37.595095, 127.088172 37.595101, 127.088166 37.595111, 127.088163 37.595117, 127.088158 37.595127, 127.088156 37.595134, 127.088152 37.595145, 127.088151 37.595151, 127.088148 37.595162, 127.088148 37.595169, 127.088147 37.595180, 127.088147 37.595186, 127.088147 37.595197, 127.088148 37.595204, 127.088150 37.595215, 127.088152 37.595221, 127.088155 37.595232, 127.088158 37.595238, 127.088162 37.595249, 127.088165 37.595255, 127.088171 37.595265, 127.088175 37.595271, 127.088182 37.595280, 127.088187 37.595286, 127.088195 37.595295, 127.088200 37.595300, 127.088210 37.595308, 127.088215 37.595313, 127.088226 37.595320, 127.088232 37.595325, 127.088243 37.595331, 127.088250 37.595335, 127.088262 37.595341, 127.088269 37.595344, 127.088282 37.595348, 127.088290 37.595351, 127.088303 37.595355, 127.088311 37.595357, 127.088324 37.595359, 127.088332 37.595361, 127.088346 37.595362, 127.088354 37.595363, 127.088368 37.595364, 127.088376 37.595364, 127.088390 37.595363, 127.088399 37.595363, 127.088412 37.595361, 127.088420 37.595360, 127.088434 37.595357, 127.088442 37.595355, 127.088455 37.595352, 127.088463 37.595349, 127.088475 37.595344, 127.088486 37.595340, 127.088486 37.595340, 127.088496 37.595336, 127.088512 37.595331, 127.088529 37.595327, 127.088546 37.595324, 127.088563 37.595323, 127.088581 37.595324, 127.088598 37.595325, 127.088615 37.595328, 127.088631 37.595333, 127.088647 37.595339, 127.088662 37.595346, 127.088676 37.595354, 127.088688 37.595363, 127.088695 37.595369, 127.088705 37.595376, 127.088712 37.595380, 127.088723 37.595387, 127.088730 37.595391, 127.088742 37.595396, 127.088749 37.595399, 127.088750 37.595400, 127.088765 37.595406, 127.088779 37.595414, 127.088792 37.595422, 127.088804 37.595432, 127.088814 37.595442, 127.088823 37.595453, 127.088831 37.595465, 127.088836 37.595473, 127.088836 37.595473, 127.088840 37.595483, 127.088846 37.595493, 127.088850 37.595498, 127.088857 37.595508, 127.088862 37.595514, 127.088870 37.595522, 127.088875 37.595528, 127.088885 37.595536, 127.088890 37.595541, 127.088901 37.595548, 127.088907 37.595552, 127.088918 37.595559, 127.088925 37.595563, 127.088937 37.595568, 127.088944 37.595571, 127.088957 37.595576, 127.088965 37.595579, 127.088978 37.595583, 127.088986 37.595584, 127.088999 37.595587, 127.089007 37.595589, 127.089021 37.595590, 127.089024 37.595590, 127.089041 37.595592, 127.089057 37.595596, 127.089073 37.595600, 127.089088 37.595606, 127.089102 37.595613, 127.089107 37.595615, 127.089118 37.595621, 127.089126 37.595624, 127.089138 37.595629, 127.089146 37.595632, 127.089159 37.595635, 127.089167 37.595637, 127.089179 37.595640, 127.089195 37.595644, 127.089210 37.595649, 127.089225 37.595655, 127.089239 37.595662, 127.089252 37.595671, 127.089263 37.595680, 127.089274 37.595691, 127.089283 37.595702, 127.089291 37.595713, 127.089297 37.595724, 127.089301 37.595730, 127.089308 37.595740, 127.089313 37.595745, 127.089323 37.595757, 127.089332 37.595768, 127.089340 37.595779, 127.089347 37.595792, 127.089351 37.595804, 127.089355 37.595817, 127.089356 37.595831, 127.089356 37.595844, 127.089354 37.595857, 127.089351 37.595870, 127.089348 37.595878, 127.089348 37.595878, 127.089344 37.595888, 127.089341 37.595899, 127.089339 37.595905, 127.089337 37.595916, 127.089336 37.595923, 127.089335 37.595934, 127.089335 37.595940, 127.089336 37.595951, 127.089337 37.595958, 127.089339 37.595969, 127.089340 37.595975, 127.089344 37.595986, 127.089346 37.595993, 127.089351 37.596003, 127.089354 37.596009, 127.089360 37.596019, 127.089364 37.596025, 127.089371 37.596034, 127.089375 37.596040, 127.089383 37.596049, 127.089389 37.596054, 127.089398 37.596062, 127.089404 37.596067, 127.089414 37.596074, 127.089421 37.596079, 127.089432 37.596085, 127.089439 37.596089, 127.089450 37.596095, 127.089458 37.596098, 127.089470 37.596103, 127.089478 37.596105, 127.089491 37.596109, 127.089499 37.596111, 127.089512 37.596114, 127.089521 37.596115, 127.089534 37.596117, 127.089543 37.596117, 127.089557 37.596118, 127.089565 37.596118, 127.089579 37.596117, 127.089587 37.596117, 127.089601 37.596115, 127.089609 37.596114, 127.089622 37.596111, 127.089630 37.596109, 127.089644 37.596106, 127.089651 37.596103, 127.089664 37.596099, 127.089671 37.596095, 127.089683 37.596090, 127.089690 37.596086, 127.089701 37.596080, 127.089708 37.596075, 127.089718 37.596068, 127.089724 37.596063, 127.089733 37.596055, 127.089739 37.596050, 127.089747 37.596041, 127.089752 37.596036, 127.089759 37.596026, 127.089763 37.596021, 127.089769 37.596011, 127.089772 37.596004, 127.089777 37.595994, 127.089779 37.595988, 127.089783 37.595977, 127.089784 37.595970, 127.089784 37.595970, 127.089788 37.595956, 127.089793 37.595943, 127.089800 37.595931, 127.089808 37.595919, 127.089818 37.595908, 127.089829 37.595897, 127.089841 37.595888, 127.089855 37.595880, 127.089869 37.595872, 127.089884 37.595866, 127.089900 37.595861, 127.089917 37.595858, 127.089934 37.595856, 127.089951 37.595855, 127.089968 37.595855, 127.089985 37.595857, 127.090001 37.595861, 127.090017 37.595865, 127.090033 37.595871, 127.090047 37.595878, 127.090056 37.595883, 127.090068 37.595888, 127.090075 37.595891, 127.090088 37.595896, 127.090095 37.595899, 127.090109 37.595903, 127.090117 37.595905, 127.090130 37.595907, 127.090138 37.595909, 127.090152 37.595910, 127.090160 37.595911, 127.090174 37.595912, 127.090182 37.595912, 127.090196 37.595911, 127.090205 37.595910, 127.090218 37.595909, 127.090226 37.595908, 127.090240 37.595905, 127.090248 37.595903, 127.090261 37.595899, 127.090269 37.595897, 127.090281 37.595892, 127.090289 37.595889, 127.090301 37.595883, 127.090308 37.595880, 127.090319 37.595873, 127.090325 37.595869, 127.090336 37.595862, 127.090341 37.595857, 127.090351 37.595849, 127.090356 37.595844, 127.090364 37.595835, 127.090369 37.595829, 127.090376 37.595820, 127.090380 37.595814, 127.090386 37.595804, 127.090390 37.595798, 127.090394 37.595788, 127.090397 37.595781, 127.090400 37.595771, 127.090402 37.595764, 127.090404 37.595753, 127.090405 37.595747, 127.090406 37.595736, 127.090406 37.595729, 127.090405 37.595718, 127.090404 37.595711, 127.090402 37.595700, 127.090401 37.595694, 127.090397 37.595683, 127.090395 37.595677, 127.090390 37.595666, 127.090387 37.595660, 127.090381 37.595650, 127.090377 37.595644, 127.090370 37.595635, 127.090366 37.595629, 127.090357 37.595620, 127.090352 37.595615, 127.090343 37.595607, 127.090337 37.595602, 127.090327 37.595595, 127.090320 37.595591, 127.090309 37.595584, 127.090302 37.595580, 127.090290 37.595575, 127.090283 37.595571, 127.090267 37.595565, 127.090252 37.595559, 127.090238 37.595552, 127.090226 37.595543, 127.090214 37.595534, 127.090203 37.595523, 127.090199 37.595519, 127.090194 37.595514, 127.090184 37.595505, 127.090179 37.595501, 127.090168 37.595493, 127.090162 37.595489, 127.090151 37.595482, 127.090144 37.595479, 127.090128 37.595471, 127.090129 37.595471, 127.090120 37.595467, 127.090107 37.595459, 127.090094 37.595450, 127.090083 37.595440, 127.090080 37.595437, 127.090071 37.595429, 127.090065 37.595424, 127.090055 37.595417, 127.090048 37.595413, 127.090037 37.595406, 127.090030 37.595402, 127.090018 37.595397, 127.090011 37.595393, 127.089999 37.595389, 127.089991 37.595386, 127.089978 37.595382, 127.089970 37.595380, 127.089965 37.595379, 127.089949 37.595375, 127.089933 37.595370, 127.089919 37.595364, 127.089905 37.595356, 127.089892 37.595348, 127.089880 37.595339, 127.089870 37.595328, 127.089861 37.595319, 127.089861 37.595319, 127.089855 37.595312, 127.089846 37.595301, 127.089839 37.595289, 127.089834 37.595276, 127.089830 37.595263, 127.089829 37.595261, 127.089826 37.595250, 127.089823 37.595244, 127.089819 37.595234, 127.089816 37.595227, 127.089810 37.595217, 127.089806 37.595211, 127.089799 37.595202, 127.089794 37.595196, 127.089786 37.595188, 127.089781 37.595182, 127.089771 37.595174, 127.089766 37.595169, 127.089755 37.595162, 127.089749 37.595158, 127.089738 37.595151, 127.089731 37.595147, 127.089719 37.595142, 127.089712 37.595139, 127.089699 37.595134, 127.089691 37.595131, 127.089678 37.595127, 127.089670 37.595126, 127.089657 37.595123, 127.089649 37.595121, 127.089635 37.595120, 127.089628 37.595119, 127.089610 37.595117, 127.089593 37.595113, 127.089576 37.595108, 127.089560 37.595102, 127.089545 37.595094, 127.089531 37.595085, 127.089522 37.595078, 127.089522 37.595078, 127.089513 37.595071, 127.089503 37.595063, 127.089497 37.595059, 127.089486 37.595052, 127.089479 37.595049, 127.089467 37.595043, 127.089459 37.595040, 127.089447 37.595035, 127.089439 37.595033, 127.089425 37.595029, 127.089410 37.595023, 127.089395 37.595017, 127.089382 37.595010, 127.089369 37.595001, 127.089357 37.594992, 127.089346 37.594982, 127.089337 37.594970, 127.089329 37.594959, 127.089323 37.594946, 127.089319 37.594937, 127.089316 37.594931, 127.089310 37.594921, 127.089306 37.594915, 127.089299 37.594905, 127.089294 37.594900, 127.089286 37.594891, 127.089281 37.594886, 127.089278 37.594883, 127.089267 37.594872, 127.089257 37.594860, 127.089249 37.594847, 127.089242 37.594834, 127.089238 37.594820, 127.089235 37.594806, 127.089234 37.594792, 127.089234 37.594787, 127.089234 37.594776, 127.089233 37.594770, 127.089231 37.594759, 127.089229 37.594752, 127.089226 37.594741, 127.089224 37.594735, 127.089219 37.594725, 127.089216 37.594719, 127.089210 37.594709, 127.089206 37.594703, 127.089199 37.594693, 127.089194 37.594688, 127.089186 37.594679, 127.089181 37.594674, 127.089172 37.594665, 127.089166 37.594661, 127.089155 37.594653, 127.089149 37.594649, 127.089138 37.594642, 127.089131 37.594639, 127.089119 37.594633, 127.089112 37.594630, 127.089099 37.594625, 127.089092 37.594622, 127.089079 37.594619, 127.089071 37.594617, 127.089057 37.594614, 127.089049 37.594613, 127.089049 37.594613, 127.089033 37.594610, 127.089019 37.594607, 127.089004 37.594602, 127.088990 37.594597, 127.088977 37.594590, 127.088965 37.594583, 127.088954 37.594574, 127.088950 37.594571, 127.088940 37.594564, 127.088933 37.594559, 127.088922 37.594553, 127.088915 37.594549, 127.088908 37.594545, 127.088894 37.594538, 127.088881 37.594530, 127.088869 37.594520, 127.088859 37.594510, 127.088849 37.594499, 127.088842 37.594487, 127.088836 37.594478, 127.088833 37.594472, 127.088825 37.594463, 127.088821 37.594457, 127.088813 37.594449, 127.088807 37.594443, 127.088798 37.594435, 127.088792 37.594430, 127.088782 37.594423, 127.088775 37.594419, 127.088764 37.594411, 127.088754 37.594402, 127.088745 37.594393, 127.088738 37.594383, 127.088732 37.594376, 127.088727 37.594370, 127.088719 37.594361, 127.088714 37.594356, 127.088704 37.594348, 127.088698 37.594343, 127.088688 37.594336, 127.088682 37.594331, 127.088673 37.594326, 127.088660 37.594318, 127.088648 37.594308, 127.088638 37.594298, 127.088628 37.594287, 127.088625 37.594282, 127.088620 37.594276, 127.088612 37.594267, 127.088607 37.594262, 127.088597 37.594254, 127.088592 37.594249, 127.088581 37.594242, 127.088572 37.594235, 127.088572 37.594235, 127.088564 37.594230, 127.088552 37.594221, 127.088541 37.594210, 127.088532 37.594199, 127.088524 37.594188, 127.088518 37.594175, 127.088515 37.594169, 127.088512 37.594163, 127.088506 37.594153, 127.088502 37.594147, 127.088495 37.594137, 127.088491 37.594132, 127.088482 37.594123, 127.088477 37.594118, 127.088468 37.594110, 127.088462 37.594105, 127.088452 37.594097, 127.088445 37.594093, 127.088434 37.594087, 127.088427 37.594083, 127.088415 37.594077, 127.088408 37.594074, 127.088401 37.594071, 127.088386 37.594065, 127.088371 37.594057, 127.088358 37.594048, 127.088346 37.594037, 127.088335 37.594026, 127.088326 37.594014, 127.088318 37.594001, 127.088312 37.593988, 127.088311 37.593987, 127.088307 37.593976, 127.088304 37.593970, 127.088298 37.593960, 127.088294 37.593954, 127.088287 37.593945, 127.088282 37.593939, 127.088274 37.593930, 127.088269 37.593925, 127.088259 37.593917, 127.088253 37.593912, 127.088243 37.593905, 127.088237 37.593900, 127.088236 37.593900, 127.088224 37.593892, 127.088213 37.593884, 127.088204 37.593875, 127.088195 37.593865, 127.088190 37.593858, 127.088190 37.593858, 127.088181 37.593846, 127.088176 37.593841, 127.088168 37.593832, 127.088163 37.593827, 127.088153 37.593818, 127.088147 37.593814, 127.088137 37.593806, 127.088131 37.593802, 127.088130 37.593802, 127.088116 37.593792, 127.088103 37.593781, 127.088092 37.593769, 127.088082 37.593757, 127.088082 37.593756, 127.088075 37.593747, 127.088070 37.593741, 127.088062 37.593732, 127.088056 37.593727, 127.088047 37.593719, 127.088041 37.593714, 127.088031 37.593707, 127.088025 37.593702, 127.088014 37.593696, 127.088007 37.593692, 127.087995 37.593686, 127.087987 37.593683, 127.087975 37.593678, 127.087967 37.593676, 127.087954 37.593672, 127.087946 37.593670, 127.087933 37.593667, 127.087925 37.593666, 127.087907 37.593664, 127.087907 37.593664, 127.087896 37.593662, 127.087879 37.593659, 127.087863 37.593654, 127.087848 37.593648, 127.087833 37.593641, 127.087819 37.593632, 127.087807 37.593623, 127.087796 37.593613, 127.087786 37.593601, 127.087778 37.593589, 127.087771 37.593577, 127.087766 37.593564, 127.087762 37.593550, 127.087761 37.593537, 127.087761 37.593523, 127.087761 37.593519, 127.087761 37.593512, 127.087760 37.593501, 127.087760 37.593494, 127.087758 37.593483, 127.087756 37.593477, 127.087754 37.593469, 127.087750 37.593454, 127.087749 37.593439, 127.087750 37.593423, 127.087751 37.593415, 127.087751 37.593404, 127.087751 37.593397, 127.087751 37.593386, 127.087750 37.593380, 127.087748 37.593369, 127.087747 37.593362, 127.087743 37.593351, 127.087741 37.593345, 127.087736 37.593335, 127.087733 37.593328, 127.087727 37.593318, 127.087723 37.593313, 127.087716 37.593303, 127.087712 37.593298, 127.087703 37.593289, 127.087698 37.593283, 127.087689 37.593275, 127.087683 37.593271, 127.087673 37.593263, 127.087666 37.593259, 127.087655 37.593252, 127.087648 37.593249, 127.087636 37.593243, 127.087629 37.593240, 127.087628 37.593239, 127.087614 37.593233, 127.087600 37.593226, 127.087587 37.593217, 127.087575 37.593208, 127.087565 37.593197, 127.087556 37.593186, 127.087548 37.593175, 127.087541 37.593162, 127.087536 37.593150, 127.087533 37.593144, 127.087527 37.593134, 127.087523 37.593128, 127.087516 37.593119, 127.087511 37.593113, 127.087503 37.593104, 127.087498 37.593099, 127.087489 37.593091, 127.087483 37.593086, 127.087473 37.593079, 127.087466 37.593075, 127.087455 37.593068, 127.087448 37.593064, 127.087436 37.593059, 127.087429 37.593055, 127.087416 37.593051, 127.087409 37.593048, 127.087392 37.593043, 127.087377 37.593038, 127.087362 37.593032, 127.087349 37.593024, 127.087336 37.593016, 127.087332 37.593013, 127.087326 37.593009, 127.087314 37.593002, 127.087307 37.592999, 127.087296 37.592993, 127.087288 37.592990, 127.087276 37.592985, 127.087268 37.592982, 127.087255 37.592979, 127.087247 37.592977, 127.087234 37.592974, 127.087225 37.592973, 127.087212 37.592971, 127.087203 37.592970, 127.087190 37.592970, 127.087181 37.592970, 127.087167 37.592970, 127.087159 37.592971, 127.087145 37.592972, 127.087137 37.592974, 127.087124 37.592976, 127.087116 37.592978, 127.087103 37.592982, 127.087095 37.592984, 127.087082 37.592989, 127.087075 37.592992, 127.087063 37.592998, 127.087056 37.593002, 127.087045 37.593008, 127.087038 37.593012, 127.087028 37.593020, 127.087022 37.593024, 127.087013 37.593032, 127.087007 37.593038, 127.086999 37.593046, 127.086994 37.593052, 127.086987 37.593061, 127.086983 37.593067, 127.086977 37.593077, 127.086974 37.593083, 127.086969 37.593094, 127.086967 37.593100, 127.086963 37.593111, 127.086962 37.593117, 127.086960 37.593128, 127.086959 37.593135, 127.086958 37.593146, 127.086958 37.593152, 127.086959 37.593163, 127.086959 37.593170, 127.086961 37.593181, 127.086963 37.593187, 127.086966 37.593198, 127.086969 37.593205, 127.086973 37.593215, 127.086976 37.593221, 127.086982 37.593231, 127.086986 37.593237, 127.086993 37.593246, 127.086998 37.593252, 127.087006 37.593261, 127.087011 37.593266, 127.087021 37.593274, 127.087027 37.593279, 127.087037 37.593286, 127.087043 37.593291, 127.087054 37.593297, 127.087061 37.593301, 127.087073 37.593307, 127.087083 37.593311))')
)
insert into app.areas (id, name, poi_code, citydata_area_nm, code_prefix, kind, admin_dong_codes, center, geom, geom_source,
                       is_demo_primary, pop_mode, pop_source_area_id)
select id, name, null, null, prefix, '달빛야장', dong::text[],
       extensions.st_pointonsurface(extensions.st_geomfromtext(wkt, 4326)),
       extensions.st_multi(extensions.st_geomfromtext(wkt, 4326)),
       'D0 boundaries.geojson', false, pop_mode, pop_src
  from src
on conflict (id) do update set pop_mode = excluded.pop_mode, pop_source_area_id = excluded.pop_source_area_id,
  admin_dong_codes = excluded.admin_dong_codes, center = excluded.center, geom = excluded.geom, geom_source = excluded.geom_source;

-- 2. 구역 6개: 상권마다 1개(골목 전체). 구역을 늘리면 가게 id 공식이 깨지므로 늘리지 않는다.
insert into app.zones (id, area_id, zone_no, name, geom, is_provisional, residential_adjacency, adjacency_note)
select a.code_prefix || '-1', a.id, 1, a.name, a.geom, true, 'one_block', '임시값. 경계·인접도는 지도를 보고 다시 정한다'
  from app.areas a
 where a.id like 'yj-%'
on conflict (id) do nothing;

-- 3. 가게 18곳, id a0000000-…-0061 ~ 0078(기존 01~60 뒤). 구역당 3곳, 가상 상호.
insert into app.stores (id, zone_id, display_name, category, geom, is_synthetic, permit_source)
select ('a0000000-0000-4000-8000-0000000000' || lpad((60 + (z.rn - 1) * 3 + s.k)::text, 2, '0'))::uuid,
       z.id,
       z.name || ' 가게 ' || chr(64 + s.k),
       '미정',
       extensions.st_setsrid(extensions.st_makepoint(
         extensions.st_x(a.center) + (s.k - 2) * 0.0006, extensions.st_y(a.center)), 4326),
       true, '{"dataset":"placeholder"}'
  from (select id, area_id, name, row_number() over (order by array_position(
                 array['yj-kondae-mat','yj-sadang-orak','yj-sadang1','yj-serosu','yj-changdong-st','yj-sangbong'], area_id)) as rn
          from app.zones where area_id like 'yj-%') z
  join app.areas a on a.id = z.area_id
  cross join (values (1),(2),(3)) as s(k)
on conflict (id) do nothing;

-- 4. 주거 계수 자리('미계산'). collector/compute_residential.py 가 채운다.
insert into app.area_coefficients (area_id, residential_ratio, basis)
select id, null, '{"status":"미계산"}'::jsonb from app.areas where id like 'yj-%'
on conflict (area_id) do nothing;

-- 5. 평소 패턴(pop_mode='pattern' 상권 = 상봉 먹자골목만). 출처 D2 본선준비/데이터/달빛야장/pop_pattern.csv, 상봉2동(11260590) 기준 168행(7요일 × 24시).
--    단계는 그 동 밤 18~02시 사분위 문턱으로 붙인 것이라 0~5시·낮 칸의 단계는 같은 문턱을 그대로 쓴 값이다. 신호 계산에는 넣지 않고 pop_note 상대 수준 문장에만 쓴다.
insert into app.area_pop_pattern (area_id, dow, hour, level, people_avg, source, period) values
  ('yj-sangbong', 0, 0, '여유', 24167, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 1, '여유', 23917, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 2, '여유', 23608, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 3, '여유', 23438, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 4, '여유', 23300, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 5, '여유', 23372, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 6, '여유', 23548, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 7, '여유', 23787, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 8, '여유', 23680, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 9, '여유', 23701, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 10, '여유', 24621, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 11, '보통', 25854, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 12, '약간 붐빔', 26504, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 13, '약간 붐빔', 26458, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 14, '약간 붐빔', 26550, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 15, '약간 붐빔', 26640, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 16, '약간 붐빔', 26778, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 17, '약간 붐빔', 26497, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 18, '약간 붐빔', 26680, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 19, '약간 붐빔', 27243, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 20, '약간 붐빔', 27256, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 21, '보통', 26225, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 22, '보통', 25063, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 0, 23, '여유', 24760, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 0, '여유', 23979, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 1, '여유', 23714, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 2, '여유', 23401, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 3, '여유', 23235, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 4, '여유', 23075, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 5, '여유', 23131, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 6, '여유', 23295, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 7, '여유', 23679, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 8, '여유', 23485, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 9, '여유', 23195, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 10, '여유', 24473, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 11, '보통', 25338, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 12, '보통', 25918, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 13, '보통', 25968, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 14, '보통', 26169, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 15, '보통', 26171, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 16, '보통', 26073, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 17, '보통', 25829, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 18, '보통', 26345, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 19, '약간 붐빔', 27135, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 20, '약간 붐빔', 27275, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 21, '약간 붐빔', 26472, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 22, '보통', 25458, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 1, 23, '보통', 24978, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 0, '여유', 24106, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 1, '여유', 23831, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 2, '여유', 23571, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 3, '여유', 23353, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 4, '여유', 23215, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 5, '여유', 23337, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 6, '여유', 23543, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 7, '여유', 23885, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 8, '여유', 23586, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 9, '여유', 23375, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 10, '여유', 24522, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 11, '보통', 25616, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 12, '보통', 26227, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 13, '보통', 26322, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 14, '약간 붐빔', 26525, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 15, '약간 붐빔', 26730, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 16, '약간 붐빔', 26630, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 17, '약간 붐빔', 26587, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 18, '약간 붐빔', 26914, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 19, '붐빔', 27803, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 20, '약간 붐빔', 27708, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 21, '약간 붐빔', 26934, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 22, '보통', 25846, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 2, 23, '보통', 25499, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 0, '여유', 24467, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 1, '여유', 24091, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 2, '여유', 23775, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 3, '여유', 23590, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 4, '여유', 23398, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 5, '여유', 23324, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 6, '여유', 23574, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 7, '여유', 23823, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 8, '여유', 23622, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 9, '여유', 23426, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 10, '여유', 24601, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 11, '보통', 25774, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 12, '보통', 26219, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 13, '보통', 26236, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 14, '보통', 26281, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 15, '보통', 26407, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 16, '보통', 26361, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 17, '보통', 26335, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 18, '약간 붐빔', 26968, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 19, '붐빔', 27772, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 20, '붐빔', 27760, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 21, '약간 붐빔', 26998, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 22, '보통', 25757, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 3, 23, '보통', 25425, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 0, '여유', 24528, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 1, '여유', 24309, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 2, '여유', 23897, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 3, '여유', 23643, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 4, '여유', 23418, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 5, '여유', 23481, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 6, '여유', 23658, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 7, '여유', 23939, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 8, '여유', 23911, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 9, '여유', 24092, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 10, '보통', 25435, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 11, '약간 붐빔', 26588, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 12, '약간 붐빔', 27152, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 13, '약간 붐빔', 27419, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 14, '붐빔', 27828, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 15, '붐빔', 28131, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 16, '붐빔', 28136, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 17, '붐빔', 28132, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 18, '붐빔', 28755, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 19, '붐빔', 29881, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 20, '붐빔', 30153, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 21, '붐빔', 29558, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 22, '붐빔', 28149, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 4, 23, '약간 붐빔', 27613, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 0, '보통', 26438, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 1, '보통', 25966, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 2, '보통', 25463, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 3, '보통', 24973, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 4, '여유', 24609, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 5, '여유', 24394, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 6, '여유', 24353, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 7, '여유', 24420, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 8, '보통', 24904, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 9, '보통', 26086, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 10, '붐빔', 28296, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 11, '붐빔', 29670, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 12, '붐빔', 30734, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 13, '붐빔', 31461, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 14, '붐빔', 31681, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 15, '붐빔', 31711, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 16, '붐빔', 31704, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 17, '붐빔', 32020, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 18, '붐빔', 32284, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 19, '붐빔', 32307, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 20, '붐빔', 31837, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 21, '붐빔', 30720, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 22, '붐빔', 29036, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 5, 23, '붐빔', 28438, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 0, '약간 붐빔', 27201, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 1, '약간 붐빔', 26576, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 2, '보통', 25921, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 3, '보통', 25430, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 4, '보통', 24976, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 5, '여유', 24693, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 6, '여유', 24387, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 7, '여유', 24299, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 8, '여유', 24197, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 9, '여유', 24767, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 10, '보통', 26112, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 11, '약간 붐빔', 26956, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 12, '약간 붐빔', 27722, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 13, '붐빔', 28376, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 14, '붐빔', 28832, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 15, '붐빔', 28905, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 16, '붐빔', 28815, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 17, '붐빔', 28676, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 18, '붐빔', 28517, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 19, '붐빔', 28005, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 20, '약간 붐빔', 27138, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 21, '보통', 26173, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 22, '보통', 25252, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30'),
  ('yj-sangbong', 6, 23, '보통', 25008, '서울 생활인구(OA-23016) 행정동별 11260590', '2026-11-01~2026-11-30')
on conflict (area_id, dow, hour) do nothing;

-- 6. 기능 스위치는 0094a 에서 false 로 넣었다(여기서 켜지 않는다). 없으면 보충.
update app.settings set value = value || '{"yajang":false}'::jsonb, updated_at = now()
 where key = 'features' and not (value ? 'yajang');

-- 7. 운영·당번·구청 계정이 지금 5곳 그대로면 6곳을 덧붙인다. 가게 계정·새 계정 기본값은 바꾸지 않는다.
update app.profiles
   set area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong,yj-kondae-mat,yj-sadang-orak,yj-sadang1,yj-serosu,yj-changdong-st,yj-sangbong}'
 where role in ('ops', 'duty', 'gu') and area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong}'::text[];

-- 8. 구역별 주택가 거리(0098, 이슈 #23): 위 임시값 'one_block'을 지도(OSM) 자료로 정한 값으로 바꾼다. 근거 ZONE_NEAR_근거.csv.
update app.zones z
   set residential_adjacency = v.adj::app.adjacency, adjacency_note = v.note
  from (values
  ('CD-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1204343340(apartments) 0m, 구역 안 89동'),
  ('CD-2', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w471333661(apartments) 0m, 구역 안 64동'),
  ('CD-3', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1287670327(apartments) 0m, 구역 안 56동'),
  ('CD-4', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1226934250(apartments) 0m, 구역 안 78동'),
  ('CS-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1469726435(apartments) 0m, 구역 안 4동'),
  ('GR-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w432034149(apartments) 0m, 구역 안 18동'),
  ('GR-2', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w358774763(residential) 0m, 구역 안 16동'),
  ('GR-3', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1078802041(apartments) 0m, 구역 안 4동'),
  ('GR-4', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1434621478(apartments) 0m, 구역 안 1동'),
  ('KD-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1040427277(apartments) 0m, 구역 안 8동'),
  ('KD-2', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1081310392(residential) 0m, 구역 안 4동'),
  ('KD-3', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1051578575(house) 0m, 구역 안 9동'),
  ('KD-4', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1051578575(house) 0m, 구역 안 16동'),
  ('KM-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1081310392(residential) 0m, 구역 안 4동'),
  ('SB-1', 'one_block', 'OSM 건물 기준(2026-12-19): OSM 자료를 못 받아(Overpass 502) 거리 미확인 — 기존 한 블록 유지'),
  ('SD-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1445778795(apartments) 0m, 구역 안 3동'),
  ('SD-2', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w638257213(apartments) 0m, 구역 안 1동'),
  ('SD-3', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1173194146(apartments) 0m, 구역 안 9동'),
  ('SD-4', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w470224909(apartments) 0m, 구역 안 8동'),
  ('SM-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1445778798(apartments) 9m'),
  ('SO-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1445462711(apartments) 0m, 구역 안 1동'),
  ('SR-1', 'one_block', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1434621478(apartments) 63m'),
  ('SS-1', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1258102162(house) 0m, 구역 안 51동'),
  ('SS-2', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1040427277(apartments) 13m'),
  ('SS-3', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w1258198274(house) 0m, 구역 안 3동'),
  ('SS-4', 'adjacent', 'OSM 건물 기준(2026-12-19): OSM 주거 건물 w801819204(apartments) 0m, 구역 안 1동')
) as v(id, adj, note)
 where z.id = v.id and (z.residential_adjacency, z.adjacency_note) is distinct from (v.adj::app.adjacency, v.note);

-- §14 민원인 회신 메일(2026-12-19) — supabase/migrations/0100_reply_email.sql 과 같다(멱등). 되돌리기: supabase/rollback/0100_reply_email_off.sql → 40초 뒤 0100_reply_email_down.sql
-- 민원인이 접수할 때 적은 이메일(선택)로 접수 확인·진행 안내·최종 회신·지자체 이관을 보낸다.
-- 원칙: 더하기만 한다(옛 API 코드가 그대로 동작). 멱등(if not exists / or replace / on conflict). 되돌리기: supabase/rollback/0100_reply_email_off.sql → 40초 뒤 0100_reply_email_down.sql
--   * 스위치: app.settings features.reply_email (기본 false). 꺼져 있으면 API 가 연락처를 저장하지 않아 두 표는 비어 있고 트리거는 아무 일도 안 한다.
--   * 새 표: report_contacts(이메일 — 개인정보는 이 표에만), mail_outbox(보낼 메일 대기. 주소·본문 없음)
--   * 트리거: 연락처 저장 → '접수 확인', 회신 승인 → '진행 안내'·'최종 회신', 상태가 지자체 이관으로 → '지자체 이관' 대기를 넣는다
--   * 함수: mail_enqueue(트리거), mail_pending, mail_purge. 예약: dalbit-mail(1분, 보낼 것이 있을 때만), dalbit-mail-purge(1시간)

-- 1. 연락처 ---------------------------------------------------------------------
create table if not exists app.report_contacts (
  report_id  uuid primary key references app.reports(id) on delete cascade,
  -- 허용 글자만(API·웹과 같은 식). 따옴표·쉼표·괄호·= 같은 글자가 든 주소는 메일 머리줄을 깨뜨린다
  email      text not null check (char_length(email) between 6 and 254 and email ~ '^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$'),
  consent_at timestamptz not null default now(),
  purge_at   timestamptz not null default now() + interval '30 days'
);
comment on table app.report_contacts is '민원인이 회신 받으려고 적은 이메일. 동의한 민원만. 최종 회신 7일 뒤(회신이 없어도 접수 30일 뒤) 지운다. 공개 조회·직원 응답·로그·AI 호출에 넣지 않는다';
create index if not exists report_contacts_purge_idx on app.report_contacts (purge_at);

-- 2. 보낼 메일 대기 ---------------------------------------------------------------
create table if not exists app.mail_outbox (
  id          bigint generated always as identity primary key,
  report_id   uuid not null references app.reports(id) on delete cascade,
  kind        text not null check (kind in ('received','progress','final','escalated')),
  reply_id    uuid references app.replies(id) on delete cascade,    -- progress·final 의 회신 글(글이 지워지면 대기도 같이)
  created_at  timestamptz not null default now(),
  state       text check (state in ('sending','done','failed','skipped')),   -- null = 보낼 차례를 기다림
  attempts    integer not null default 0,
  next_try_at timestamptz not null default now(),
  claimed_at  timestamptz,
  sent_at     timestamptz,
  last_error  text check (char_length(last_error) <= 80)            -- 오류 종류 이름만(주소·본문 없음)
);
comment on table app.mail_outbox is '민원인에게 보낼 메일 대기·기록. 주소와 본문은 없다(보낼 때 report_contacts·replies 에서 읽는다)';
-- 같은 민원·같은 종류·같은 회신 글은 한 번만
create unique index if not exists mail_outbox_once
  on app.mail_outbox (report_id, kind, coalesce(reply_id, '00000000-0000-0000-0000-000000000000'::uuid));
create index if not exists mail_outbox_pending on app.mail_outbox (next_try_at) where state is null;
create index if not exists mail_outbox_report_idx on app.mail_outbox (report_id);

-- 3. 권한(0004 와 같은 규칙: RLS 켜고 dalbit_api 만) --------------------------------
do $$
declare t text;
begin
  foreach t in array array['report_contacts','mail_outbox']
  loop
    execute format('alter table app.%I enable row level security', t);
    execute format('revoke all on app.%I from public', t);
    execute format('revoke all on app.%I from anon, authenticated', t);
    execute format('drop policy if exists %I on app.%I', 'api_' || t, t);
    execute format('create policy %I on app.%I for all to dalbit_api using (true) with check (true)', 'api_' || t, t);
  end loop;
end $$;
grant select, insert, update, delete on app.report_contacts, app.mail_outbox to dalbit_api;
grant usage, select on all sequences in schema app to dalbit_api;

-- 4. 대기 넣기(트리거) -------------------------------------------------------------
-- API 코드가 아니라 DB 에 둔다: 자동 이관(sla_tick)·수동 이관·묶음 회신이 모두 같은 길을 지난다.
-- security definer + 예외 삼키기: 누가(어떤 역할이) 회신·상태를 바꾸든, 메일 대기를 못 넣는 일이 접수·회신 승인·이관을 실패시키지 않는다.
create or replace function app.mail_enqueue() returns trigger
language plpgsql security definer set search_path = app, pg_temp as $$
begin
  if tg_table_name = 'report_contacts' then
    insert into app.mail_outbox (report_id, kind) values (new.report_id, 'received') on conflict do nothing;
  elsif tg_table_name = 'replies' then
    if exists (select 1 from app.report_contacts c where c.report_id = new.report_id) then
      insert into app.mail_outbox (report_id, kind, reply_id)
      values (new.report_id, coalesce(new.approved_kind, 'final'), new.id) on conflict do nothing;
      if coalesce(new.approved_kind, 'final') = 'final' then   -- 최종 회신 7일 뒤 지운다
        update app.report_contacts set purge_at = least(purge_at, now() + interval '7 days') where report_id = new.report_id;
      end if;
    end if;
  elsif tg_table_name = 'reports' then
    if new.status = 'escalated' then
      insert into app.mail_outbox (report_id, kind)
      select new.id, 'escalated' where exists (select 1 from app.report_contacts c where c.report_id = new.id)
      on conflict do nothing;
    elsif new.status = 'hidden' then   -- 숨긴 민원에는 회신하지 않는다 → 주소도 바로 지울 대상
      update app.report_contacts set purge_at = now() where report_id = new.id;
    end if;
  end if;
  return null;
exception when others then
  raise warning 'mail_enqueue 건너뜀(%): %', tg_table_name, sqlstate;
  return null;
end $$;
revoke all on function app.mail_enqueue() from public;

drop trigger if exists mail_enqueue_contact on app.report_contacts;
create trigger mail_enqueue_contact after insert on app.report_contacts
  for each row execute function app.mail_enqueue();
drop trigger if exists mail_enqueue_reply on app.replies;
create trigger mail_enqueue_reply after insert or update of approved_at on app.replies
  for each row when (new.approved_at is not null) execute function app.mail_enqueue();
drop trigger if exists mail_enqueue_status on app.reports;
create trigger mail_enqueue_status after update of status on app.reports
  for each row when (new.status is distinct from old.status and new.status in ('escalated','hidden'))
  execute function app.mail_enqueue();

-- 5. 보낼 것이 있나 · 기한 지난 주소 지우기 -------------------------------------------
-- 스위치가 꺼져 있거나 하루 넘은 대기만 남았으면 API 를 부르지 않는다
create or replace function app.mail_pending() returns boolean
language sql stable set search_path = app, pg_temp as $$
  select coalesce((app.setting('features')->>'reply_email')::boolean, false)
     and exists (select 1 from app.mail_outbox
                  where created_at > now() - interval '24 hours'
                    and ((state is null and next_try_at <= now())
                      or (state = 'sending' and claimed_at < now() - interval '5 minutes')))
$$;

create or replace function app.mail_purge() returns integer
language plpgsql set search_path = app, pg_temp as $$
declare n integer;
begin
  delete from app.report_contacts where purge_at <= now();
  get diagnostics n = row_count;
  -- 주소가 지워져 못 보내게 됐거나 하루 넘게 못 보낸 대기는 닫는다(맡은 채 멈춘 것 포함). 30일 지난 기록은 지운다
  update app.mail_outbox o set state = 'skipped'
   where (o.state is null or (o.state = 'sending' and o.claimed_at < now() - interval '5 minutes'))
     and (o.created_at <= now() - interval '24 hours'
          or not exists (select 1 from app.report_contacts c where c.report_id = o.report_id));
  delete from app.mail_outbox where created_at < now() - interval '30 days';
  return n;
end $$;

grant execute on function app.mail_pending(), app.mail_purge() to dalbit_api;

-- 6. 스위치(기본 꺼짐). 켜기: update app.settings set value = jsonb_set(value, '{reply_email}', 'true') where key = 'features';
update app.settings set value = value || '{"reply_email": false}'::jsonb
 where key = 'features' and not (value ? 'reply_email');

-- 7. 예약 작업 -------------------------------------------------------------------
do $$
begin
  if not exists (select 1 from pg_extension where extname = 'pg_cron') then
    raise notice 'pg_cron 이 꺼져 있다: 메일 발송·주소 삭제 예약을 건너뛴다';
    return;
  end if;
  perform cron.schedule('dalbit-mail-purge', '23 * * * *', $c$select app.mail_purge()$c$);
  if exists (select 1 from pg_extension where extname = 'pg_net') then
    -- 접수·회신 승인 요청 안에서 바로 보내고, 그때 못 보낸 것과 다시 보낼 것을 여기서 챙긴다
    perform cron.schedule('dalbit-mail', '* * * * *',
      $c$select app.call_internal('/api/internal/mail/dispatch', '{}'::jsonb, 20000) where app.mail_pending()$c$);
  end if;
end $$;

-- §15 구역 경계 v2(2026-12-19) — 원본은 supabase/migrations/0102a_zones_v2_geom.sql(경계만) 또는 0102b_zones_v2_geom_adj.sql(경계+주택가 거리 v2, 둘 중 하나) (좌표 약 95KB라 여기에 복사하지 않는다). 되돌리기: supabase/rollback/0102a_zones_v2_geom_down.sql / 0102b_zones_v2_geom_adj_down.sql
-- 바뀌는 것: 5개 상권 20구역의 geom(2×2 격자 → 큰길·골목 블록 기준 경계), is_provisional=true 유지, 새 구역 밖이 된 시드 가게의 위치.
-- 그대로인 것: id·zone_no·name·qr_token·accepting, residential_adjacency·adjacency_note(§10 8번, 0098 값). 달빛야장 6곳(yj-*)은 상권마다 구역 1개(골목 전체)라 건드리지 않는다.
-- 새 DB 순서: §10(2×2 시드) → §11 → … → §14 → 이 절. 상권 경계(app.areas.geom)가 실제 영역(OA-21285)으로 적재된 DB에서만 0102 검사를 통과한다(bbox_placeholder 면 일부러 실패한다).
-- 이 절은 실행하는 SQL이 아니라 계약(구역 20행의 최종 모양)을 적어 둔 것이다. 지금 구역을 보려면:
--   select id, residential_adjacency, is_provisional, round(extensions.st_area(geom::extensions.geography)) as m2 from app.zones order by id;
