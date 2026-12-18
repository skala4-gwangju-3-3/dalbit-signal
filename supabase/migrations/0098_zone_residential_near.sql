-- 0098_zone_residential_near — 구역별 주택가 거리를 지도(OSM) 자료로 정함 (이슈 #23, 2026-12-19)
-- 기준: 구역 경계에서 가장 가까운 주거 건물(apartments·residential·house 등)까지 20m 이하 맞닿음, 80m 이하 한 블록, 그 밖 떨어짐. 근거는 ZONE_NEAR_근거.csv.
-- 여러 번 돌려도 같은 결과다. 순서: 이 파일 적용 → API 배포(코드는 값을 표에서 읽으므로 순서가 바뀌어도 깨지지 않는다).
-- 이미 저장된 신호·할 일은 그대로 두고, 다음 신호 계산(15분 주기)·15시 할 일 생성부터 새 값을 쓴다.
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
