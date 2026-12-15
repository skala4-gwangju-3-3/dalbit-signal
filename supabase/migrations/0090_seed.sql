-- 0090_seed — contracts/schema.sql §10 를 그대로 옮긴 파일(계약 원본은 contracts/schema.sql). 손으로 고치지 않는다.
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

