-- 0102b_zones_v2_geom_adj 되돌리기: 구역 경계와 가게 위치를 적용 직전 값(0102b 가 만든 백업 표)으로 되돌린다.
-- 백업 표가 없으면(0102b 를 적용한 적이 없거나 이미 되돌림) 아무것도 바꾸지 않고 멈춘다.
-- 예비 수단(백업 표가 지워졌을 때만): 아래 맨 끝 주석의 2×2 식(0090·0092 와 같다)으로 구역을 다시 만들고 가게는 collector/load_permits.py --stores 로 다시 놓는다.
begin;

do $$
begin
  if to_regclass('app.zones_before_0102b') is null or to_regclass('app.stores_before_0102b') is null then
    raise exception '0102b 백업 표가 없다. 되돌릴 것이 없거나 이미 되돌렸다';
  end if;
  if (select count(*) from app.zones_before_0102b) <> 20 then
    raise exception '0102b 백업 구역이 20개가 아니다';
  end if;
end $$;

update app.zones z
   set geom = b.geom, is_provisional = b.is_provisional, residential_adjacency = b.residential_adjacency, adjacency_note = b.adjacency_note
  from app.zones_before_0102b b
 where b.id = z.id;

update app.stores s
   set geom = b.geom, category = b.category, tm_x = b.tm_x, tm_y = b.tm_y, permit_source = b.permit_source
  from app.stores_before_0102b b
 where b.id = s.id;

do $$
declare n_bad int; n_out int;
begin
  select count(*) into n_bad from app.zones z join app.zones_before_0102b b on b.id = z.id where not extensions.st_equals(z.geom, b.geom);
  select count(*) into n_out from app.stores s join app.zones z on z.id = s.zone_id
   where s.active and z.area_id in ('seongsu-cafe','kondae','sadang','garosu','changdong') and not extensions.st_contains(z.geom, s.geom);
  if n_bad > 0 or n_out > 0 then
    raise exception '되돌리기 검사 실패: 구역 불일치 %, 구역 밖 가게 %', n_bad, n_out;
  end if;
end $$;

drop table app.zones_before_0102b;
drop table app.stores_before_0102b;

commit;

-- 예비 2×2 식(백업 표를 쓸 수 없을 때):
-- update app.zones z
--    set geom = extensions.st_multi(extensions.st_intersection(a.geom, extensions.st_makeenvelope(
--          case when z.zone_no in (1,3) then extensions.st_xmin(a.geom) else (extensions.st_xmin(a.geom) + extensions.st_xmax(a.geom)) / 2 end,
--          case when z.zone_no in (3,4) then extensions.st_ymin(a.geom) else (extensions.st_ymin(a.geom) + extensions.st_ymax(a.geom)) / 2 end,
--          case when z.zone_no in (1,3) then (extensions.st_xmin(a.geom) + extensions.st_xmax(a.geom)) / 2 else extensions.st_xmax(a.geom) end,
--          case when z.zone_no in (3,4) then (extensions.st_ymin(a.geom) + extensions.st_ymax(a.geom)) / 2 else extensions.st_ymax(a.geom) end, 4326)))
--   from app.areas a where a.id = z.area_id and a.id in ('seongsu-cafe','kondae','sadang','garosu','changdong');
