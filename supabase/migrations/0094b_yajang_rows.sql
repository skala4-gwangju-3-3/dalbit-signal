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
