-- 0002_types_tables — contracts/schema.sql §2~§5 를 그대로 옮긴 파일(계약 원본은 contracts/schema.sql). 손으로 고치지 않는다.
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
  id                    text primary key check (id ~ '^(SS|KD)-[1-9]$'),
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
  gu         text not null check (gu in ('성동구','광진구')),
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
  area_ids     text[] not null default '{seongsu-cafe,kondae}',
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
  public_code      text not null unique check (public_code ~ '^(SS|KD)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$'),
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

