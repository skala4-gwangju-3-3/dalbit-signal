"""생활인구(250m, 행정동별) → '새벽 4시 ÷ 밤 23시' 주거 비율(금·토 밤 기준) → app.area_coefficients, app.areas.admin_dong_codes.

기준은 hwayang_population.py 와 같다: 0~5시는 전날 밤에 붙여 요일을 센다(토요일 새벽 4시 = 금요일 밤).
금(4)·토(5) 밤의 시간대별 평균을 먼저 반올림한 뒤 04시 ÷ 23시.
성수카페거리가 걸치는 행정동은 영역(OA-21285)과 행정동 경계(vuski/admdongkor ver20260201, 행정동 코드 8자리=adm_cd2 앞 8자리)의
겹침 면적으로 정했다. 경계 파일은 저장소에 넣지 않았다(analyze_overlap 를 --geojson 으로 다시 돌리면 같은 표가 나온다).
사용: uv run python compute_residential.py [--dry-run] [--geojson PATH]
      uv run python compute_residential.py --areas sadang,garosu,changdong --geojson PATH [--dry-run]
        → 그 상권만: 영역과 행정동 경계 겹침 10% 이상인 행정동을 골라 같은 기준으로 계산해 넣는다(성수·건대는 건드리지 않음).
      uv run python compute_residential.py --yajang [--area-dongs yj-sangbong=11260XXX,...] [--dry-run]
      uv run python compute_residential.py --area-dongs yj-kondae-mat=11215710 [--dry-run]
        → 상권 → 행정동 **직접 지정**. 경계 겹침 계산·geojson·DB 조회가 필요 없다(dry-run 은 DB 에 접속하지 않는다).
          --yajang 은 common.YJ_AREAS 의 동 코드를 쓰고, --area-dongs 가 같은 상권을 덮어쓴다. 동이 여럿이면 '+'로 잇는다(a=코드1+코드2).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import common

LP_DIR = common.RAW / "생활인구250m_202611"
SOURCE = "compute_residential.py (hwayang_population.py 와 같은 방식)"
MONTH = "2026-11"
# 행정동 코드(8자리, 골목상권 행정동 코드표 golmok.seoul.go.kr/images/adstrd_code.pdf 및 OA-22160 로 확인)
DONG_NAMES = {
    "11215710": "화양동",
    "11200650": "성수1가1동",
    "11200660": "성수1가2동",
    "11200670": "성수2가1동",
    "11200690": "성수2가3동",
}
# 상권 → 계산에 쓰는 행정동. 건대는 기존 값(0.794)과 같은 화양동. 성수는 영역과 행정동 겹침 10% 이상인 둘(추정).
AREA_DONGS = {
    "kondae": ["11215710"],
    "seongsu-cafe": ["11200690", "11200670"],
}
OVERLAP_MIN_PCT = 10.0


# ---------- 순수 함수 ----------


def night_of(day: date, hour: int) -> date:
    """0~5시는 전날 밤에 붙인다."""
    return day - timedelta(days=1) if hour < 6 else day


def parse_row(row: list[str]) -> tuple[date, int, str, float] | None:
    """[일자, 시간, 행정동코드, 합계, ...] → (date, hour, code, total). 깨진 줄은 None."""
    try:
        d = row[0].strip().strip('"')
        day = date(int(d[:4]), int(d[4:6]), int(d[6:8]))
        hour = int(row[1].strip().strip('"'))
        code = row[2].strip().strip('"').strip()
        total = float(row[3].strip().strip('"'))
    except (ValueError, IndexError):
        return None
    return day, hour, code, total


def hourly_means(records: list[tuple[date, int, float]], weekdays=(4, 5)) -> dict[int, float]:
    """records: (일자, 시, 합계). 밤 기준 요일이 weekdays(0=월)인 것만, 시간대별 평균."""
    acc: dict[int, list[float]] = defaultdict(list)
    for day, hour, total in records:
        if night_of(day, hour).weekday() in weekdays:
            acc[hour].append(total)
    return {h: sum(v) / len(v) for h, v in acc.items()}


def residential_ratio(h04: float, h23: float) -> float:
    if not h23:
        raise ZeroDivisionError("23시 인구가 0")
    return h04 / h23


def combine_dongs(means_by_dong: dict[str, dict[int, float]], codes: list[str]) -> dict[int, float]:
    """여러 행정동을 합친 시간대별 평균(동별 평균을 더함)."""
    hours = set.intersection(*(set(means_by_dong[c]) for c in codes))
    return {h: sum(means_by_dong[c][h] for c in codes) for h in hours}


def night_counts(records: list[tuple[date, int, float]], weekdays=(4, 5)) -> dict[int, int]:
    n: dict[int, set] = defaultdict(set)
    for day, hour, _ in records:
        nd = night_of(day, hour)
        if nd.weekday() in weekdays:
            n[hour].add(nd)
    return {h: len(v) for h, v in n.items()}


# ---------- 입력 ----------


def read_living_pop(codes: set[str]) -> tuple[dict[str, list[tuple[date, int, float]]], dict]:
    recs: dict[str, list[tuple[date, int, float]]] = defaultdict(list)
    info = {"files": 0, "rows": 0, "bad": 0, "first": None, "last": None}
    common.require_raw(LP_DIR)
    for f in sorted(LP_DIR.glob("250_LOCAL_RESD_ADMDONG_*.csv")):
        info["files"] += 1
        with open(f, encoding="cp949", newline="") as fh:
            rd = csv.reader(fh, delimiter=";", quotechar='"')
            next(rd)
            for row in rd:
                info["rows"] += 1
                p = parse_row(row)
                if p is None:
                    info["bad"] += 1
                    continue
                day, hour, code, total = p
                info["first"] = min(info["first"] or day, day)
                info["last"] = max(info["last"] or day, day)
                if code in codes:
                    recs[code].append((day, hour, total))
    return recs, info


def analyze_overlap(geojson_path: Path, areas: list[str] | None = None) -> list[tuple]:
    """상권 영역과 행정동 경계 겹침(%) 표. PostGIS 로 계산한다. 반환 (area, code, name, 겹침 ㎡, 상권 대비 %).
    areas 가 없으면 예전처럼 성동·광진 행정동만, 있으면 서울 전체 행정동에서 그 상권만 본다."""
    g = json.loads(Path(geojson_path).read_text(encoding="utf-8"))
    if areas:
        feats = [f for f in g["features"] if str(f["properties"]["sgg"]).startswith("11")]
    else:
        feats = [f for f in g["features"] if f["properties"]["sgg"] in ("11200", "11215")]
    with common.connect() as c:
        c.execute("create temp table _d (code text, nm text, geom extensions.geometry) on commit drop")
        c.cursor().executemany(
            "insert into _d values (%s,%s,extensions.st_makevalid(extensions.st_setsrid(extensions.st_geomfromgeojson(%s),4326)))",
            [(f["properties"]["adm_cd2"][:8], f["properties"]["adm_nm"], json.dumps(f["geometry"])) for f in feats],
        )
        return c.execute(
            """select a.id, d.code, d.nm,
                      round(st_area(st_intersection(a.geom, d.geom)::geography))::int,
                      round((100 * st_area(st_intersection(a.geom, d.geom)::geography) / st_area(a.geom::geography))::numeric, 1)
                 from app.areas a join _d d on st_intersects(a.geom, d.geom)
                where %s::text[] is null or a.id = any(%s::text[])
                order by a.id, 4 desc""",
            (areas, areas),
        ).fetchall()


def pick_dongs(overlap: list[tuple], area: str, min_pct: float = OVERLAP_MIN_PCT) -> list[tuple[str, str, float]]:
    """겹침 표에서 그 상권의 (코드, 동 이름, %) 중 min_pct 이상만, 겹침 큰 순."""
    rows = [(code, nm.split()[-1], float(pct)) for a, code, nm, _m2, pct in overlap if a == area and float(pct) >= min_pct]
    return sorted(rows, key=lambda r: -r[2])


def main_areas(area_ids: list[str], geojson: Path, dry_run: bool) -> int:
    """새 상권의 주거 비율. 성수와 같은 기준(겹침 10% 이상 행정동 합산, 금·토 밤 04시 ÷ 23시)."""
    ov = analyze_overlap(geojson, area_ids)
    chosen = {a: pick_dongs(ov, a) for a in area_ids}
    codes = {c for v in chosen.values() for c, _n, _p in v}
    recs, info = read_living_pop(codes)
    means = {c: hourly_means(recs[c]) for c in recs}
    nights = {c: night_counts(recs[c]) for c in recs}
    lines = [f"- 생활인구 파일 {info['files']}개, {info['rows']:,}행(깨진 줄 {info['bad']}), 기간 {info['first']}~{info['last']}",
             "- 기준: 성수와 같다. 영역(OA-21285)과 행정동 경계(vuski/admdongkor ver20260201) 겹침이 상권 면적의 10% 이상인 행정동을 합산,"
             " 금·토 밤(0~5시는 전날 밤) 시간대별 평균을 반올림한 뒤 04시 ÷ 23시. 행정동 선택은 겹침만으로 정한 추정이다.", "",
             "| 상권 | 행정동(코드) | 겹침 ㎡ | 상권 대비 % | 사용 |", "|---|---|---|---|---|"]
    for a, code, nm, m2, pct in ov:
        used = "사용" if any(c == code for c, _n, _p in chosen[a]) else "뺌(10% 미만)"
        lines.append(f"| {a} | {nm.split()[-1]}({code}) | {m2:,} | {pct} | {used} |")
    lines += ["", "| 상권 | 행정동 | 04시 평균 | 23시 평균 | 비율 | 04시 밤 수 | 23시 밤 수 |", "|---|---|---|---|---|---|---|"]
    results = {}
    for a in area_ids:
        cs = [c for c, _n, _p in chosen[a] if c in means and 4 in means[c] and 23 in means[c]]
        missing = [c for c, _n, _p in chosen[a] if c not in cs]
        if not cs:
            lines.append(f"| {a} | (생활인구에 맞는 행정동 없음: {missing}) | - | - | - | - | - |")
            continue
        for c in cs:
            h04, h23 = round(means[c][4]), round(means[c][23])
            nm = next(n for cc, n, _p in chosen[a] if cc == c)
            lines.append(f"| {a} | {nm}({c}) | {h04:,} | {h23:,} | {round(residential_ratio(h04, h23), 3)} | {nights[c][4]} | {nights[c][23]} |")
        comb = combine_dongs(means, cs)
        h04, h23 = round(comb[4]), round(comb[23])
        ratio = round(residential_ratio(h04, h23), 3)
        results[a] = (h04, h23, ratio, cs, missing)
        lines.append(f"| **{a} 합산** | {'+'.join(n for c2, n, _p in chosen[a] if c2 in cs)} | {h04:,} | {h23:,} | **{ratio}** | | |")
    print("\n".join(lines))
    if dry_run:
        return 0
    with common.connect() as conn:
        for a, (h04, h23, ratio, cs, missing) in results.items():
            names = {c: n for c, n, _p in chosen[a]}
            pcts = {c: p for c, _n, p in chosen[a]}
            basis = {
                "dong": "+".join(names[c] for c in cs) + "(추정: 영역 겹침 " + "+".join(f"{pcts[c]}%" for c in cs) + ")",
                "dong_codes": cs,
                "h04": h04,
                "h23": h23,
                "days": "금·토",
                "month": MONTH,
                "source": SOURCE,
                "estimate": True,
                "overlap_min_pct": OVERLAP_MIN_PCT,
                "per_dong": {names[c]: {"h04": round(means[c][4]), "h23": round(means[c][23]),
                                        "ratio": round(residential_ratio(round(means[c][4]), round(means[c][23])), 3)} for c in cs},
            }
            if missing:
                basis["missing_in_living_pop"] = missing
            conn.execute(
                """insert into app.area_coefficients (area_id, residential_ratio, basis, computed_at) values (%s, %s, %s::jsonb, now())
                   on conflict (area_id) do update set residential_ratio = excluded.residential_ratio, basis = excluded.basis, computed_at = now()""",
                (a, ratio, json.dumps(basis, ensure_ascii=False)),
            )
            conn.execute("update app.areas set admin_dong_codes = %s where id = %s", (cs, a))
        conn.commit()
        print(conn.execute("select area_id, residential_ratio, basis->>'dong' from app.area_coefficients order by 1").fetchall())
    common.append_log_section(f"4b. 주거 비율 — {', '.join(area_ids)}(compute_residential.py --areas)", "\n".join(lines) + "\n")
    return 0


def parse_area_dongs(text: str | None) -> dict[str, list[str]]:
    """'yj-a=11215710,yj-b=11620630+11590620' → {상권: [동 코드 8자리, ...]}. 상권 id 는 표에 있어야 하고 코드는 숫자 8자리."""
    out: dict[str, list[str]] = {}
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        area, sep, codes = part.partition("=")
        area = area.strip()
        cs = [c.strip() for c in codes.split("+") if c.strip()]
        if not sep or not cs:
            raise SystemExit(f"--area-dongs 형식 오류: '{part}' (상권=코드[+코드])")
        if area not in common.AREAS and area not in common.YJ_AREAS:
            raise SystemExit(f"모르는 상권: {area}")
        bad = [c for c in cs if not (c.isdigit() and len(c) == 8)]
        if bad:
            raise SystemExit(f"행정동 코드는 숫자 8자리여야 한다: {bad}")
        out[area] = cs
    return out


def yajang_dongs() -> dict[str, list[str]]:
    """common.YJ_AREAS 에 코드가 정해진 상권 → [동 코드]. 코드가 없는 곳(상봉)은 빠진다."""
    return {a: [v[2]] for a, v in common.YJ_AREAS.items() if v[2]}


def main_direct(area_dongs: dict[str, list[str]], dry_run: bool) -> int:
    """상권 → 행정동 직접 지정. 겹침 계산 없이 성수와 같은 기준(금·토 밤 04시 ÷ 23시)으로 주거 비율을 낸다."""
    codes = {c for v in area_dongs.values() for c in v}
    recs, info = read_living_pop(codes)
    means = {c: hourly_means(recs[c]) for c in recs}
    nights = {c: night_counts(recs[c]) for c in recs}
    names = {v[2]: v[3] for v in common.YJ_AREAS.values() if v[2]} | DONG_NAMES
    lines = [f"- 생활인구 파일 {info['files']}개, {info['rows']:,}행(깨진 줄 {info['bad']}), 기간 {info['first']}~{info['last']}",
             "- 기준: 상권이 속한 행정동을 사람이 직접 지정(겹침 계산 없음). 금·토 밤(0~5시는 전날 밤) 시간대별 평균을 반올림한 뒤 04시 ÷ 23시.", "",
             "| 상권 | 행정동(코드) | 04시 평균 | 23시 평균 | 비율 | 04시 밤 수 | 23시 밤 수 |", "|---|---|---|---|---|---|---|"]
    results = {}
    for a, cs_all in area_dongs.items():
        cs = [c for c in cs_all if c in means and 4 in means[c] and 23 in means[c]]
        missing = [c for c in cs_all if c not in cs]
        if not cs:
            lines.append(f"| {a} | (생활인구에 없는 행정동: {missing}) | - | - | - | - | - |")
            continue
        for c in cs:
            h04, h23 = round(means[c][4]), round(means[c][23])
            lines.append(f"| {a} | {names.get(c, c)}({c}) | {h04:,} | {h23:,} | {round(residential_ratio(h04, h23), 3)} | {nights[c][4]} | {nights[c][23]} |")
        comb = combine_dongs(means, cs)
        h04, h23 = round(comb[4]), round(comb[23])
        ratio = round(residential_ratio(h04, h23), 3)
        results[a] = (h04, h23, ratio, cs, missing)
        if len(cs) > 1:
            lines.append(f"| **{a} 합산** | {'+'.join(names.get(c, c) for c in cs)} | {h04:,} | {h23:,} | **{ratio}** | | |")
    print("\n".join(lines))
    if len(results) != len(area_dongs):
        print(f"[오류] 계산하지 못한 상권 {sorted(set(area_dongs) - set(results))}: 동 코드가 생활인구 파일에 없다")
    if dry_run:
        print("[dry-run] DB 에 쓰지 않음")
        return 0 if len(results) == len(area_dongs) else 1
    with common.connect() as conn:
        for a, (h04, h23, ratio, cs, missing) in results.items():
            basis = {
                "dong": "+".join(names.get(c, c) for c in cs) + "(직접 지정)",
                "dong_codes": cs,
                "h04": h04,
                "h23": h23,
                "days": "금·토",
                "month": MONTH,
                "source": SOURCE,
                "estimate": False,
                "assignment": "direct",
                "per_dong": {names.get(c, c): {"h04": round(means[c][4]), "h23": round(means[c][23]),
                                               "ratio": round(residential_ratio(round(means[c][4]), round(means[c][23])), 3)} for c in cs},
            }
            if missing:
                basis["missing_in_living_pop"] = missing
            conn.execute(
                """insert into app.area_coefficients (area_id, residential_ratio, basis, computed_at) values (%s, %s, %s::jsonb, now())
                   on conflict (area_id) do update set residential_ratio = excluded.residential_ratio, basis = excluded.basis, computed_at = now()""",
                (a, ratio, json.dumps(basis, ensure_ascii=False)),
            )
            conn.execute("update app.areas set admin_dong_codes = %s where id = %s", (cs, a))
        conn.commit()
    common.append_log_section(f"4c. 주거 비율(행정동 직접 지정) — {', '.join(results)}", "\n".join(lines) + "\n")
    return 0 if len(results) == len(area_dongs) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--geojson", default=None, help="행정동 경계 geojson(겹침 표 재계산용, 선택)")
    ap.add_argument("--areas", default=None, help="이 상권만 겹침으로 행정동을 골라 계산(쉼표). --geojson 필요")
    ap.add_argument("--yajang", action="store_true", help="달빛야장 6곳(common.YJ_AREAS)의 행정동을 직접 지정으로 계산(동 코드 없는 상봉은 --area-dongs 로)")
    ap.add_argument("--area-dongs", default=None, help="상권=행정동코드[+코드] 쉼표 목록. 겹침 계산 없이 이 동으로 계산")
    args = ap.parse_args()
    if args.yajang or args.area_dongs:
        if args.areas:
            raise SystemExit("--areas(겹침 계산)와 --yajang/--area-dongs(직접 지정)는 같이 쓸 수 없다")
        dongs = yajang_dongs() if args.yajang else {}
        dongs.update(parse_area_dongs(args.area_dongs))
        if not dongs:
            raise SystemExit("계산할 상권이 없다")
        if args.yajang:
            lacking = [a for a in common.YJ_AREAS if a not in dongs]
            if lacking:
                print(f"[주의] 행정동 코드가 없어 건너뜀: {lacking} (--area-dongs 로 지정)")
        return main_direct(dongs, args.dry_run)
    if args.areas:
        if not args.geojson:
            raise SystemExit("--areas 에는 --geojson(행정동 경계)이 필요하다")
        return main_areas(common.parse_areas(args.areas, common.NEW_AREAS), Path(args.geojson), args.dry_run)

    all_codes = {c for v in AREA_DONGS.values() for c in v} | set(DONG_NAMES)
    recs, info = read_living_pop(all_codes)
    print(f"생활인구 파일 {info['files']}개, {info['rows']:,}행, 깨진 줄 {info['bad']}, 기간 {info['first']}~{info['last']}")
    means = {c: hourly_means(recs[c]) for c in recs}
    nights = {c: night_counts(recs[c]) for c in recs}

    lines = [f"- 생활인구 파일 {info['files']}개, {info['rows']:,}행(깨진 줄 {info['bad']}), 기간 {info['first']}~{info['last']}"]
    lines.append("- 기준: 금·토 밤(0~5시는 전날 밤), 시간대별 평균을 반올림한 뒤 04시 ÷ 23시")
    lines.append("")
    lines.append("| 행정동 | 코드 | 04시 평균 | 23시 평균 | 비율 | 04시 밤 수 | 23시 밤 수 |")
    lines.append("|---|---|---|---|---|---|---|")
    per_dong = {}
    for code in sorted(DONG_NAMES, key=lambda c: (c != "11215710", c)):
        if code not in means:
            continue
        h04, h23 = round(means[code][4]), round(means[code][23])
        per_dong[code] = (h04, h23, round(residential_ratio(h04, h23), 3))
        lines.append(f"| {DONG_NAMES[code]} | {code} | {h04:,} | {h23:,} | {per_dong[code][2]} | {nights[code][4]} | {nights[code][23]} |")

    results = {}
    for area, codes in AREA_DONGS.items():
        comb = combine_dongs(means, codes)
        h04, h23 = round(comb[4]), round(comb[23])
        results[area] = (h04, h23, round(residential_ratio(h04, h23), 3), codes)

    # 0.794 재현 확인
    hy04, hy23, hy_ratio = per_dong["11215710"]
    reproduced = (hy04, hy23, hy_ratio) == (28752, 36193, 0.794)
    lines.append("")
    lines.append(
        f"- 화양동 재현: 04시 {hy04:,} ÷ 23시 {hy23:,} = {hy_ratio} → 기대(28,752 ÷ 36,193 = 0.794) {'재현됨' if reproduced else '재현되지 않음'}"
    )

    if args.geojson:
        ov = analyze_overlap(Path(args.geojson))
        lines.append("")
        lines.append("| 상권 | 행정동 | 겹침 면적(㎡) | 상권 대비 % |")
        lines.append("|---|---|---|---|")
        for a, code, nm, m2, pct in ov:
            lines.append(f"| {a} | {nm.split()[-1]}({code}) | {m2:,} | {pct} |")
        print("겹침 표 계산함")

    s = results["seongsu-cafe"]
    sd = per_dong
    lines.append("")
    lines.append(
        f"- 성수카페거리(추정): 영역과 겹치는 행정동 중 10% 이상인 성수2가3동(72.9%)·성수2가1동(25.3%)을 합쳐 "
        f"04시 {s[0]:,} ÷ 23시 {s[1]:,} = {s[2]}. 단독값: 성수2가3동 {sd['11200690'][2]}, 성수2가1동 {sd['11200670'][2]}. "
        "성수1가1동(1.7%)·성수1가2동(0.1%)은 영역과 거의 겹치지 않아 뺐다. "
        "'어느 행정동이 상권 주민의 주거를 대표하는가'는 영역 겹침만으로 정한 추정이다."
    )
    print("\n".join(lines))

    if args.dry_run:
        return 0
    with common.connect() as conn:
        # 성수
        basis = {
            "dong": "성수2가3동+성수2가1동(추정: 영역 겹침 72.9%+25.3%)",
            "dong_codes": results["seongsu-cafe"][3],
            "h04": s[0],
            "h23": s[1],
            "days": "금·토",
            "month": MONTH,
            "source": SOURCE,
            "estimate": True,
            "per_dong": {DONG_NAMES[c]: {"h04": sd[c][0], "h23": sd[c][1], "ratio": sd[c][2]} for c in ("11200690", "11200670")},
        }
        conn.execute(
            """insert into app.area_coefficients (area_id, residential_ratio, basis, computed_at) values ('seongsu-cafe', %s, %s::jsonb, now())
               on conflict (area_id) do update set residential_ratio = excluded.residential_ratio, basis = excluded.basis, computed_at = now()""",
            (s[2], json.dumps(basis, ensure_ascii=False)),
        )
        conn.execute("update app.areas set admin_dong_codes = %s where id = 'seongsu-cafe'", (results["seongsu-cafe"][3],))
        # 건대: 재현되면 근거만 갱신(값 0.794 그대로), 안 되면 건드리지 않는다
        conn.execute("update app.areas set admin_dong_codes = %s where id = 'kondae'", (["11215710"],))
        if reproduced:
            kb = {
                "dong": "화양동",
                "dong_codes": ["11215710"],
                "h04": hy04,
                "h23": hy23,
                "days": "금·토",
                "month": MONTH,
                "source": SOURCE,
                "note": "건대입구역 영역은 자양4동 55%·화양동 27.5%·자양3동 17%에 걸치지만 달빛야장이 있는 화양동 값을 쓴다(기존 결정)",
            }
            conn.execute(
                "update app.area_coefficients set residential_ratio = %s, basis = %s::jsonb, computed_at = now() where area_id = 'kondae'",
                (hy_ratio, json.dumps(kb, ensure_ascii=False)),
            )
        conn.commit()
        print(conn.execute("select area_id, residential_ratio, basis->>'dong', computed_at from app.area_coefficients order by 1").fetchall())
    common.append_log_section("4. 주거 비율(compute_residential.py)", "\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
