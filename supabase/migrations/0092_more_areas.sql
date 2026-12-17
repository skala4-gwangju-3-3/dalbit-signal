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
