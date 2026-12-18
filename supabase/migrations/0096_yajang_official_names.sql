-- 0096_yajang_official_names — 달빛야장 1기 6곳을 정식 이름(띄어쓰기 없음)으로 (2026-12-18)
-- 용어집 3장 기준. 0094b 는 이미 적용했으므로 고치지 않고 이 파일로 바꾼다. 여러 번 돌려도 같은 결과다.
-- 순서: 코드(옛 이름·새 이름 모두 받음)가 먼저 올라간 뒤 적용한다.

with n(id, new_name, old_name) as (values
  ('yj-kondae-mat',   '건대맛의거리',     '건대 맛의거리'),
  ('yj-sadang-orak',  '사당오락달빛야장', '사당오락 달빛야장'),
  ('yj-sadang1',      '사당1동먹자골목',  '사당1동 먹자골목'),
  ('yj-serosu',       '세로수길',         '세로수길'),
  ('yj-changdong-st', '창동역상점가',     '창동역 상점가'),
  ('yj-sangbong',     '상봉먹자골목',     '상봉 먹자골목')
), a as (
  update app.areas t set name = n.new_name from n where t.id = n.id and t.name <> n.new_name returning t.id
), z as (
  update app.zones t set name = n.new_name from n where t.area_id = n.id and t.zone_no = 1 and t.name = n.old_name returning t.id
)
update app.stores s
   set display_name = replace(s.display_name, n.old_name || ' 가게 ', n.new_name || ' 가게 ')
  from app.zones zz join n on zz.area_id = n.id
 where s.zone_id = zz.id and n.old_name <> n.new_name and s.display_name like n.old_name || ' 가게 %';
