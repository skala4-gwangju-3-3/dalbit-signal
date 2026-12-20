"""구별 일반음식점 인허가(성동·광진 OA-18655/18656, 동작·관악·서초·강남·도봉 LOCALDATA_072404_<구>, 노원·중랑은 같은 fetch_permits.py 로 NW·JR) → app.permit_restaurants,
시드 가게(구역마다 3곳) 갱신.

- 영업 중(TRDSTATEGBN=01)만. 쓰는 열은 MGTNO·TRDSTATEGBN·UPTAENM·X·Y(+검증용 RDNWHLADDR). 상호(BPLCNM)·전화(SITETEL) 열은
  열 번호 선택에서 아예 빼서 값을 가져오지도, 저장하지도 않는다(csv 모듈은 줄을 쪼개긴 하지만 그 열의 값은 어디에도 붙잡지 않는다).
- X·Y 는 EPSG:5174(중부원점). pyproj 로 4326 으로 바꾼다. 변환식 두 가지(epsg / towgs84)를 카카오 좌표화 20곳으로 비교해 고른다.
사용:
  uv run python load_permits.py                  # 적재(변환식 기본 epsg 또는 --variant)
  uv run python load_permits.py --verify-only [--areas sadang,garosu,changdong]  # 카카오로 20곳 검증(그 상권 구역 안 음식점에서 뽑음)
  uv run python load_permits.py --stores [--areas sadang,garosu,changdong]       # 그 상권 시드 가게만 갱신(기본 all)
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pyproj import CRS, Transformer

import common

PERMIT_DIR = common.RAW / "인허가_일반음식점"
FILES = {  # 파일 이름 앞부분 → (구, 데이터셋). 새 다섯 구는 서울 열린데이터광장 OpenAPI 서비스 이름(fetch_permits.py로 받음)
    "성동구": ("성동구", "OA-18655"),
    "광진구": ("광진구", "OA-18656"),
    "동작구": ("동작구", "LOCALDATA_072404_DJ"),  # 사당역(동작·관악·서초 경계)
    "관악구": ("관악구", "LOCALDATA_072404_GA"),
    "서초구": ("서초구", "LOCALDATA_072404_SC"),
    "강남구": ("강남구", "LOCALDATA_072404_GN"),  # 가로수길
    "도봉구": ("도봉구", "LOCALDATA_072404_DB"),  # 창동 신경제 중심지(중랑천 서쪽)
    "노원구": ("노원구", "LOCALDATA_072404_NW"),  # 창동 신경제 중심지(중랑천 동쪽, CD-2·CD-4)
    "중랑구": ("중랑구", "LOCALDATA_072404_JR"),  # 상봉 먹자골목(달빛야장, P22)
}
DATASET_BY_GU = {gu: ds for gu, ds in FILES.values()}
# 읽는 열(허용 목록). 상호·전화 열은 절대 넣지 않는다.
WANTED = ("MGTNO", "TRDSTATEGBN", "UPTAENM", "X", "Y")
VERIFY_EXTRA = ("RDNWHLADDR",)
FORBIDDEN = ("BPLCNM", "SITETEL")

TOWGS84 = "+towgs84=-115.80,474.99,674.11,1.16,-2.31,-1.63,6.43"
PROJ_5174_TOWGS84 = (
    "+proj=tmerc +lat_0=38 +lon_0=127.0028902777778 +k=1 +x_0=200000 +y_0=500000 +ellps=bessel " + TOWGS84 + " +units=m +no_defs"
)

# 현장 범위(아홉 구 대략): 이 안이면 '정상'(통계만, 건너뛰지 않음)
FIELD_LAT = (37.44, 37.70)
FIELD_LON = (126.90, 127.12)
# 건너뛰는 범위(서울 전체보다 약간 넉넉): 변환이 터무니없는 값
SANE_LAT = (37.40, 37.70)
SANE_LON = (126.80, 127.25)

SEED = 20261216


# ---------- 순수 함수 ----------


def select_columns(header: list[str], extra: tuple[str, ...] = ()) -> dict[str, int]:
    """필요한 열의 번호만 돌려준다. 금지 열(상호·전화)을 요청하면 오류."""
    want = (*WANTED, *extra)
    bad = [c for c in want if c in FORBIDDEN]
    if bad:
        raise ValueError(f"읽으면 안 되는 열: {bad}")
    clean = [h.lstrip("\ufeff").strip() for h in header]
    missing = [c for c in want if c not in clean]
    if missing:
        raise ValueError(f"열이 없다: {missing}")
    return {c: clean.index(c) for c in want}


def make_transformer(variant: str) -> Transformer:
    if variant == "epsg":
        return Transformer.from_crs(CRS.from_epsg(5174), CRS.from_epsg(4326), always_xy=True)
    if variant == "towgs84":
        return Transformer.from_crs(CRS.from_proj4(PROJ_5174_TOWGS84), CRS.from_epsg(4326), always_xy=True)
    raise ValueError(variant)


def to_float(s: str) -> float | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) and v != 0 else None


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def in_range(lon: float, lat: float, lat_r: tuple[float, float], lon_r: tuple[float, float]) -> bool:
    return lat_r[0] <= lat <= lat_r[1] and lon_r[0] <= lon <= lon_r[1]


@dataclass
class FileStats:
    name: str
    gu: str
    dataset: str
    source: str
    rows: int = 0
    open_rows: int = 0
    closed_rows: int = 0
    dup_open: int = 0
    missing_xy: int = 0
    out_of_sane: int = 0
    out_of_field: int = 0
    kept: int = 0
    first_mod: str = ""
    items: list[tuple] = field(default_factory=list)  # (mgtno, uptae, x, y, lon, lat)


def clean_road_address(addr: str) -> str:
    """카카오 주소 검색용: '서울특별시 광진구 능동로 103, 1층 (화양동)' → '서울특별시 광진구 능동로 103'."""
    a = re.sub(r"\(.*?\)", " ", addr)
    a = a.split(",")[0]
    return re.sub(r"\s+", " ", a).strip()


def read_permit_file(path: Path, transformer: Transformer, with_addr: bool = False) -> tuple[FileStats, dict[str, str]]:
    """영업 중 행만 읽는다. with_addr=True 면 {mgtno: 도로명주소}도(검증용, 메모리에만) 돌려준다."""
    gu_key = path.name.split("_", 1)[0]
    gu, dataset = FILES[gu_key]
    m = re.search(r"(LOCALDATA_[^.]+)", path.name)
    st = FileStats(path.name, gu, dataset, m.group(1) if m else path.stem)
    addrs: dict[str, str] = {}
    seen: set[str] = set()
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rd = csv.reader(fh)
        header = next(rd)
        ix = select_columns(header, VERIFY_EXTRA if with_addr else ())
        i_m, i_s, i_u, i_x, i_y = (ix[c] for c in WANTED)
        i_a = ix.get("RDNWHLADDR")
        for row in rd:
            if len(row) <= max(ix.values()):
                continue
            st.rows += 1
            if row[i_s].strip() != "01":
                st.closed_rows += 1
                continue
            st.open_rows += 1
            mgtno = row[i_m].strip()
            if mgtno in seen:
                st.dup_open += 1
                continue
            seen.add(mgtno)
            x, y = to_float(row[i_x]), to_float(row[i_y])
            if not mgtno or x is None or y is None:
                st.missing_xy += 1
                continue
            lon, lat = transformer.transform(x, y)
            if not in_range(lon, lat, SANE_LAT, SANE_LON):
                st.out_of_sane += 1
                continue
            if not in_range(lon, lat, FIELD_LAT, FIELD_LON):
                st.out_of_field += 1  # 건너뛰지는 않는다(성동·광진 가장자리일 수 있음). 비율만 기록
            st.kept += 1
            st.items.append((mgtno, row[i_u].strip() or None, x, y, lon, lat))
            if with_addr and i_a is not None:
                addrs[mgtno] = row[i_a].strip()
    return st, addrs


def list_files() -> list[Path]:
    common.require_raw(PERMIT_DIR)
    return sorted(p for p in PERMIT_DIR.glob("*.csv") if p.name.split("_", 1)[0] in FILES)


# ---------- DB ----------


def upsert_permits(conn, stats: list[FileStats]) -> int:
    n = 0
    sql = """insert into app.permit_restaurants (mgtno, gu, uptae, geom, tm_x, tm_y, source)
             values (%s, %s, %s, extensions.st_setsrid(extensions.st_makepoint(%s, %s), 4326), %s, %s, %s)
             on conflict (mgtno) do update
               set gu = excluded.gu, uptae = excluded.uptae, geom = excluded.geom,
                   tm_x = excluded.tm_x, tm_y = excluded.tm_y, source = excluded.source, loaded_at = now()"""
    with conn.cursor() as cur:
        for st in stats:
            rows = [(m, st.gu, u, lon, lat, round(x, 3), round(y, 3), st.source) for (m, u, x, y, lon, lat) in st.items]
            cur.executemany(sql, rows)
            n += len(rows)
        # 파일에 더는 없는(폐업·삭제) 행 정리: 이번에 적재한 mgtno 가 아닌 것
        keep = [it[0] for st in stats for it in st.items]
        cur.execute("delete from app.permit_restaurants where not (mgtno = any(%s))", (keep,))
    return n


STORE_SQL = """
with zc as (
  select z.id as zone_id, z.area_id, z.geom,
         case when extensions.st_contains(z.geom, extensions.st_centroid(z.geom)) then extensions.st_centroid(z.geom)
              else extensions.st_pointonsurface(z.geom) end as c
    from app.zones z
), cand as (
  select zc.zone_id, p.mgtno, p.uptae, p.geom, p.tm_x, p.tm_y, p.gu,
         extensions.st_contains(zc.geom, p.geom) as inside,
         extensions.st_distance(zc.c::extensions.geography, p.geom::extensions.geography) as d
    from zc
    join app.areas a on a.id = zc.area_id and a.id = any(%(areas)s)
    join app.permit_restaurants p on extensions.st_contains(a.geom, p.geom)
), ranked as (
  select *, row_number() over (partition by zone_id order by inside desc, d, mgtno) as rk
    from cand
), slots as (
  select s.id as store_id, s.zone_id,
         row_number() over (partition by s.zone_id order by s.id) as rk
    from app.stores s join app.zones z2 on z2.id = s.zone_id
   where s.is_synthetic and z2.area_id = any(%(areas)s)
)
update app.stores s
   set geom = r.geom, category = coalesce(r.uptae, '미정'), tm_x = r.tm_x, tm_y = r.tm_y,
       permit_source = jsonb_build_object('dataset', %(ds)s::jsonb ->> r.gu, 'mgtno', r.mgtno)
  from slots sl join ranked r on r.zone_id = sl.zone_id and r.rk = sl.rk
 where s.id = sl.store_id
returning s.id, s.zone_id, r.inside, round(r.d)::int as d_m, s.category
"""


def update_stores(conn, areas: list[str]) -> list[tuple]:
    rows = conn.execute(STORE_SQL, {"areas": areas, "ds": json.dumps(DATASET_BY_GU, ensure_ascii=False)}).fetchall()
    return sorted(rows, key=lambda r: str(r[0]))


# ---------- 카카오 검증 ----------


def kakao_geocode(addr: str) -> tuple[float, float] | None:
    import httpx

    key = common.get_secret("KAKAO_REST_API_KEY")
    r = httpx.get(
        "https://dapi.kakao.com/v2/local/search/address.json",
        params={"query": addr, "size": 1},
        headers={"Authorization": f"KakaoAK {key}"},
        timeout=10,
    )
    r.raise_for_status()
    docs = r.json().get("documents") or []
    if not docs:
        return None
    return float(docs[0]["x"]), float(docs[0]["y"])


def summarize_distances(ds: list[float]) -> dict:
    if not ds:
        return {"n": 0, "median": None, "max": None}
    return {"n": len(ds), "median": round(statistics.median(ds), 1), "max": round(max(ds), 1), "mean": round(statistics.fmean(ds), 1)}


def verdict(summary: dict) -> bool:
    return summary["n"] > 0 and summary["median"] <= 30 and summary["max"] <= 100


def verify(conn, target: int = 20, max_calls: int = 32, areas: list[str] | None = None, per_gu: int = 0) -> dict:
    """구역 안 영업 중 음식점 무작위(시드 고정)에서 카카오로 좌표화되는 target 곳을 모아 두 변환식을 비교한다."""
    cache_path = common.private_tmp_dir() / "dalbit_kakao_verify_cache.json"
    cache: dict[str, list[float] | None] = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}

    inside_rows = conn.execute(
        """select p.mgtno, p.gu from app.permit_restaurants p join app.zones z on extensions.st_contains(z.geom, p.geom)
            where z.area_id = any(%s) order by p.mgtno""", (areas or list(common.AREAS),)).fetchall()
    inside = [r[0] for r in inside_rows]
    rng = random.Random(SEED)
    if per_gu:
        # 구마다 per_gu 곳 이상: 구별로 섞은 뒤 번갈아 뽑는다
        by_gu: dict[str, list[str]] = {}
        for m, g in inside_rows:
            by_gu.setdefault(g, []).append(m)
        lists = [rng.sample(v, min(len(v), per_gu * 3)) for _g, v in sorted(by_gu.items())]
        picks = [x for i in range(max(map(len, lists), default=0)) for lst in lists if i < len(lst) for x in [lst[i]]]
        target = max(target, per_gu * len(lists))
        max_calls = max(max_calls, per_gu * len(lists) * 2)
    else:
        picks = rng.sample(inside, min(len(inside), max_calls + 8))
    # 주소를 읽는다(메모리에만)
    addr_by: dict[str, str] = {}
    tx = make_transformer("epsg")
    for f in list_files():
        _, a = read_permit_file(f, tx, with_addr=True)
        addr_by.update(a)
    tm = {m: (float(x), float(y)) for m, x, y in conn.execute(
        "select mgtno, tm_x, tm_y from app.permit_restaurants where mgtno = any(%s)", (picks,)).fetchall()}

    results = []
    calls = 0
    for m in picks:
        if len(results) >= target or calls >= max_calls:
            break
        raw_addr = addr_by.get(m, "")
        q = clean_road_address(raw_addr)
        if not q:
            continue
        if q in cache:
            hit = cache[q]
        else:
            hit = kakao_geocode(q)
            calls += 1
            cache[q] = list(hit) if hit else None
            cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        if hit:
            results.append((m, q, hit))
    gu_of = dict(conn.execute("select mgtno, gu from app.permit_restaurants where mgtno = any(%s)", ([m for m, _q, _h in results],)).fetchall())
    out: dict = {"picked": len(picks), "kakao_calls": calls, "used": len(results), "variants": {},
                 "per_gu": {g: sum(1 for m, _q, _h in results if gu_of.get(m) == g) for g in sorted(set(gu_of.values()))}}
    for variant in ("epsg", "towgs84"):
        t = make_transformer(variant)
        ds = []
        for m, _q, (kx, ky) in results:
            x, y = tm[m]
            lon, lat = t.transform(x, y)
            ds.append(haversine_m(lon, lat, kx, ky))
        out["variants"][variant] = {**summarize_distances(ds), "pass": verdict(summarize_distances(ds)), "distances": [round(d, 1) for d in ds],
                                    "by_gu": {g: summarize_distances([d for (m, _q, _h), d in zip(results, ds, strict=True) if gu_of.get(m) == g])
                                              for g in sorted(set(gu_of.values()))}}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["epsg", "towgs84"], default=None, help="변환식(기본: DB 설정 없으면 epsg)")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--stores", action="store_true", help="시드 가게(구역마다 3곳) 갱신")
    ap.add_argument("--per-gu", type=int, default=0, help="--verify-only 에서 구마다 최소 몇 곳(0이면 무작위 20곳)")
    ap.add_argument("--areas", default=None, help="--stores·--verify-only 대상 상권(쉼표, 기본 all)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    areas = common.parse_areas(args.areas, tuple(common.AREAS))

    if args.verify_only:
        with common.connect() as conn:
            res = verify(conn, areas=areas, per_gu=args.per_gu)
        print(json.dumps({k: v for k, v in res.items() if k != "variants"}, ensure_ascii=False))
        for v, s in res["variants"].items():
            print(v, {k: s[k] for k in ("n", "median", "max", "mean", "pass")}, "구별:", s["by_gu"])
        (common.private_tmp_dir() / "dalbit_permit_verify.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        return 0

    if args.stores:
        with common.connect() as conn:
            rows = update_stores(conn, areas)
            conn.commit()
        for r in rows:
            print(*r)
        print("가게 갱신:", len(rows))
        return 0

    variant = args.variant or "epsg"
    tx = make_transformer(variant)
    stats = []
    for f in list_files():
        st, _ = read_permit_file(f, tx)
        stats.append(st)
        print(
            f"{st.name}: 읽음 {st.rows}, 영업중 {st.open_rows}, 폐업 등 {st.closed_rows}, 중복 {st.dup_open}, "
            f"좌표 결측 {st.missing_xy}, 범위밖(서울 밖) {st.out_of_sane}, 현장범위 밖 {st.out_of_field}, 적재 {st.kept}"
        )
    got = {st.gu for st in stats}
    lacking = sorted({gu for gu, _ in FILES.values()} - got)
    if args.dry_run:
        print(f"[dry-run] 구 {len(got)}개 읽음, 합계 적재 {sum(st.kept for st in stats)}" + (f", 없는 구 {lacking}" if lacking else ""))
        return 0
    if lacking:
        # upsert_permits 는 이번에 읽지 않은 mgtno 를 모두 지운다. 구 파일이 하나라도 빠지면 그 구 음식점이 통째로 사라진다.
        raise SystemExit(f"원자료에 없는 구 {lacking}: 이대로 적재하면 그 구의 음식점이 지워진다. 파일을 모두 받은 뒤 다시 실행하라.")
    with common.connect() as conn:
        n = upsert_permits(conn, stats)
        conn.commit()
        total = conn.execute("select count(*) from app.permit_restaurants").fetchone()[0]
        if {st.gu for st in stats} >= {gu for gu, _ in FILES.values()}:  # 일곱 구를 다 읽었을 때만 출처 행 수를 고친다
            conn.execute("update app.data_sources set rows = %s where id = 'permits'", (sum(st.rows for st in stats),))
        conn.commit()
    print(f"변환식={variant}, upsert {n}, 표 행 수 {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
