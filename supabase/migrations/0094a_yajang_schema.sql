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
