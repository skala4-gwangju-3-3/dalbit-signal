"""OA-21285 '서울시 주요 121장소 영역'(WGS84)에서 운영 상권(common.AREAS, 5곳) 경계를 읽어
app.areas.geom 을 원본으로 바꾸고, 구역(zones) 경계를 시드(0090)와 같은 2x2 분할+교차로 다시 계산한다.

zones 의 id·qr_token 은 바꾸지 않는다(geom 만 UPDATE). 멱등.
사용: uv run python load_places.py [--dry-run] [--areas sadang,garosu,changdong | all(기본)]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import common
from shp import polygon_wkt, read_zip_shapefile

ZIP = common.RAW / "citydata_장소" / "서울시 주요 121장소 영역.zip"
POI_TO_AREA = {poi: area_id for area_id, (poi, _place, _short) in common.AREAS.items()}
SOURCE = "OA-21285 영역 파일"

# 시드(0090_seed.sql)와 같은 분할. q.no: 1=좌상, 2=우상, 3=좌하, 4=우하
ZONE_QUADRANT_SQL = """
with q as (
  select z.id as zone_id, z.zone_no, a.id as area_id, a.geom as ageom,
         extensions.st_xmin(a.geom) as x0, extensions.st_xmax(a.geom) as x1,
         extensions.st_ymin(a.geom) as y0, extensions.st_ymax(a.geom) as y1
    from app.zones z join app.areas a on a.id = z.area_id
   where a.id = %(area)s
), env as (
  select zone_id, area_id, ageom,
         extensions.st_makeenvelope(
           case when zone_no in (1,3) then x0 else (x0 + x1) / 2 end,
           case when zone_no in (3,4) then y0 else (y0 + y1) / 2 end,
           case when zone_no in (1,3) then (x0 + x1) / 2 else x1 end,
           case when zone_no in (3,4) then (y0 + y1) / 2 else y1 end,
           4326) as e
    from q
), cut as (
  select zone_id, ageom, e,
         extensions.st_collectionextract(extensions.st_intersection(ageom, e), 3) as g
    from env
)
select zone_id, g, e, ageom from cut
"""


def source_zip() -> Path:
    common.require_raw(ZIP)
    return ZIP


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--areas", default=None, help="쉼표로 나눈 상권 id(기본 all)")
    args = ap.parse_args()
    only = set(common.parse_areas(args.areas, tuple(common.AREAS)))
    poi_to_area = {poi: a for poi, a in POI_TO_AREA.items() if a in only}

    recs = read_zip_shapefile(source_zip())
    found = {r.attrs.get("AREA_CD"): r for r in recs if r.attrs.get("AREA_CD") in poi_to_area}
    missing = set(poi_to_area) - set(found)
    if missing:
        print(f"영역 파일에 없음: {sorted(missing)}")
        return 1

    report: list[str] = []
    with common.connect() as conn:
        for poi, area_id in poi_to_area.items():
            rec = found[poi]
            npts = sum(len(p) for p in rec.parts)
            wkt = polygon_wkt(rec.parts)
            print(f"{poi} {rec.attrs.get('AREA_NM')}: 고리 {len(rec.parts)}개, 점 {npts}개")
            conn.execute(
                """update app.areas
                      set geom = extensions.st_multi(extensions.st_collectionextract(
                                   extensions.st_makevalid(extensions.st_setsrid(extensions.st_geomfromtext(%s), 4326)), 3)),
                          geom_source = %s
                    where id = %s""",
                (wkt, SOURCE, area_id),
            )
            # 센터는 건드리지 않는다(시드 값 유지). 경계가 유효한지 확인
            ok, area_m2, n_after = conn.execute(
                "select st_isvalid(geom), st_area(geom::extensions.geography)::int, st_npoints(geom) from app.areas where id = %s",
                (area_id,),
            ).fetchone()
            report.append(f"- {area_id} ({poi}): 점 {npts}개 → DB {n_after}점, 유효={ok}, 면적 {area_m2:,} ㎡")

            # 구역 재계산(시드와 같은 로직)
            rows = conn.execute(ZONE_QUADRANT_SQL, {"area": area_id}).fetchall()
            for zone_id, g, env, _ageom in rows:
                # g 는 geometry hex. 비어 있는지 DB 에서 판정
                empty = conn.execute("select st_isempty(%s::extensions.geometry)", (g,)).fetchone()[0] if g else True
                if empty:
                    # 교차가 비면: 사분면 사각형에서 가장 가까운 상권 경계 조각(상권 전체와의 최단 점 주변 60m 원 ∩ 상권)으로 채운다
                    conn.execute(
                        """update app.zones z set geom = extensions.st_multi(extensions.st_collectionextract(
                             extensions.st_intersection(
                               a.geom,
                               extensions.st_buffer(extensions.st_closestpoint(a.geom, extensions.st_centroid(%s::extensions.geometry)),
                                                    0.0006)), 3))
                           from app.areas a where a.id = z.area_id and z.id = %s""",
                        (env, zone_id),
                    )
                    report.append(f"  - {zone_id}: 사분면과 상권이 겹치지 않아 가장 가까운 점 주변 약 60m 조각으로 대체(임시)")
                else:
                    conn.execute(
                        "update app.zones set geom = extensions.st_multi(%s::extensions.geometry) where id = %s",
                        (g, zone_id),
                    )
            for zid, zarea, zpts, zvalid, zempty in conn.execute(
                """select id, st_area(geom::extensions.geography)::int, st_npoints(geom), st_isvalid(geom), st_isempty(geom)
                     from app.zones where area_id = %s order by id""",
                (area_id,),
            ).fetchall():
                report.append(f"  - {zid}: 면적 {zarea:,} ㎡, 점 {zpts}개, 유효={zvalid}, 비어있음={zempty}")
        if args.dry_run:
            conn.rollback()
            print("[dry-run] 롤백했다")
        else:
            conn.commit()
            print("커밋")
    print("\n".join(report))
    if not args.dry_run:
        title = "1. 장소 경계(load_places.py)" if only >= set(common.FIRST_AREAS) else f"1b. 장소 경계 — {', '.join(sorted(only))}(load_places.py)"
        common.append_log_section(title, "\n".join(report) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
