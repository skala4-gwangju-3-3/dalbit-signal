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
--   * 경계는 임시 사각형(geom_source='bbox_placeholder'). D0 결과(본선준비/데이터/달빛야장/boundaries.geojson)가 오면 이 파일의 좌표를 바꾼다.
--     center·사각형 좌표는 골목 위치에서 잡은 어림값이다(D0 전까지).
--   * 가게 상호는 가상. 위치·업태는 collector/load_permits.py --stores 가 인허가 실자료로 바꾼다(그 전에는 업태 '미정').
--   * poi_code·citydata_area_nm 은 null(서울시 실시간 장소가 아니다). kind='달빛야장'.

-- 1. 상권 6곳. (id, 이름, 접두어, 중심 lon/lat, 주거 비율 행정동, pop_mode, pop_source_area_id)
--    사각형 = 중심 ± (0.0020 lon, 0.0012 lat) ≈ 180m × 130m
with src(id, name, prefix, lon, lat, dong, pop_mode, pop_src) as (values
  ('yj-kondae-mat',  '건대 맛의거리',   'KM', 127.0700, 37.5388, '{11215710}', 'borrowed', 'kondae'),
  ('yj-sadang-orak', '사당오락 달빛야장', 'SO', 126.9825, 37.4722, '{11620630}', 'borrowed', 'sadang'),
  ('yj-sadang1',     '사당1동 먹자골목', 'SM', 126.9790, 37.4770, '{11590620}', 'borrowed', 'sadang'),
  ('yj-serosu',      '세로수길',        'SR', 127.0250, 37.5205, '{11680510}', 'borrowed', 'garosu'),   -- D0: 121장소 경계에서 300m 넘으면 pattern
  ('yj-changdong-st','창동역 상점가',    'CS', 127.0482, 37.6528, '{11320514}', 'borrowed', 'changdong'),-- D0: 121장소 경계에서 300m 넘으면 pattern
  ('yj-sangbong',    '상봉 먹자골목',    'SB', 127.0930, 37.5970, '{}',         'pattern',  null)        -- 행정동 코드는 D0 확정 뒤
)
insert into app.areas (id, name, poi_code, citydata_area_nm, code_prefix, kind, admin_dong_codes, center, geom, geom_source,
                       is_demo_primary, pop_mode, pop_source_area_id)
select id, name, null, null, prefix, '달빛야장', dong::text[],
       extensions.st_setsrid(extensions.st_makepoint(lon, lat), 4326),
       extensions.st_multi(extensions.st_makeenvelope(lon - 0.0020, lat - 0.0012, lon + 0.0020, lat + 0.0012, 4326)),
       'bbox_placeholder', false, pop_mode, pop_src
  from src
on conflict (id) do update set pop_mode = excluded.pop_mode, pop_source_area_id = excluded.pop_source_area_id;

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

-- 5. 평소 패턴(pop_mode='pattern' 상권). D2 결과 본선준비/데이터/달빛야장/pop_pattern.csv 가 오면 아래처럼 넣는다.
--    insert into app.area_pop_pattern (area_id, dow, hour, level, people_avg, source, period) values
--      ('yj-sangbong', 0, 18, '보통', 12345.6, '서울 생활인구(OA-23016)', '2026-11'), … on conflict (area_id, dow, hour) do nothing;

-- 6. 기능 스위치는 0094a 에서 false 로 넣었다(여기서 켜지 않는다). 없으면 보충.
update app.settings set value = value || '{"yajang":false}'::jsonb, updated_at = now()
 where key = 'features' and not (value ? 'yajang');

-- 7. 운영·당번·구청 계정이 지금 5곳 그대로면 6곳을 덧붙인다. 가게 계정·새 계정 기본값은 바꾸지 않는다.
update app.profiles
   set area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong,yj-kondae-mat,yj-sadang-orak,yj-sadang1,yj-serosu,yj-changdong-st,yj-sangbong}'
 where role in ('ops', 'duty', 'gu') and area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong}'::text[];
