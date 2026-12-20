"""S-DoT 설치 위치(xlsx) + 주간 CSV 5개 → app.sdot_sensors / app.sdot_hourly 적재, 센서 제외 규칙 판정.

- 운영 상권(common.AREAS) 경계 300m 안 센서만 적재한다(무료 DB 500MB). --areas 로 그 상권 근처 센서만 다시 볼 수 있다.
- 원자료는 센서당 1시간 1건(매시 07분 전후)이라 시간별 집계는 같은 시(KST)의 값을 평균/최대/최소로 묶는 것이다.
- 소음 열: 최대 소음(24), 평균 소음(25), 최소 소음(26) (헤더로 찾는다). '*****'·빈칸·범위 밖 값은 결측.
- 제외 규칙(app.settings 'sensor_exclusion'): 파일의 마지막 주 168시간에서 시간별 평균 소음의 표준편차 < std_7d_min_db → flat_values,
  유효 시간 결측률 > missing_rate_max → too_many_missing. stale(마지막 수신 3시간)은 파일만이라 뺀다.
  둘 다 해당하면 too_many_missing(자료 부족이 더 근본 문제)을 먼저 적고 stats 에 둘 다 남긴다.
사용: uv run python load_sdot.py [--dry-run] [--areas sadang,garosu,changdong | all(기본) | yajang(달빛야장 6곳, 반경 300m 그대로)]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import common

KST = timezone(timedelta(hours=9))
SDOT_DIR = common.RAW / "sdot_env"
XLSX = SDOT_DIR / "S-DoT_환경정보_설치위치정보.xlsx"
RADIUS_M = 300
NOISE_VALID = (10.0, 150.0)
PERIOD = (datetime(2026, 11, 2, tzinfo=KST), datetime(2026, 12, 7, tzinfo=KST))  # [from, to)
LAST_WEEK = (datetime(2026, 11, 30, tzinfo=KST), datetime(2026, 12, 7, tzinfo=KST))


# ---------- 순수 함수 ----------


def parse_time(s: str) -> datetime | None:
    """'2026-11-02_00:07:00' 또는 '2026-10-20_11-07-20'(구형) → KST datetime."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})[_ ](\d{2})[:\-](\d{2})[:\-](\d{2})", (s or "").strip())
    if not m:
        return None
    y, mo, d, h, mi, se = (int(v) for v in m.groups())
    try:
        return datetime(y, mo, d, h, mi, se, tzinfo=KST)
    except ValueError:
        return None


def parse_noise(s: str) -> float | None:
    s = (s or "").strip().rstrip(".")
    if not s or "*" in s:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if NOISE_VALID[0] <= v <= NOISE_VALID[1] else None


def floor_hour(dt: datetime) -> datetime:
    return dt.replace(minute=0, second=0, microsecond=0)


@dataclass
class HourAgg:
    avg_vals: list[float]
    max_vals: list[float]
    min_vals: list[float]

    def result(self) -> tuple[float | None, float | None, float | None]:
        return (
            round(statistics.fmean(self.avg_vals), 2) if self.avg_vals else None,
            round(max(self.max_vals), 2) if self.max_vals else None,
            round(min(self.min_vals), 2) if self.min_vals else None,
        )


def aggregate_hourly(records: list[tuple[datetime, float | None, float | None, float | None]]) -> dict[datetime, tuple]:
    """records: (시각, 최대, 평균, 최소) → {시(KST): (avg, max, min)}. 셋 다 결측인 시간은 뺀다."""
    acc: dict[datetime, HourAgg] = defaultdict(lambda: HourAgg([], [], []))
    for ts, mx, av, mn in records:
        a = acc[floor_hour(ts)]
        if av is not None:
            a.avg_vals.append(av)
        if mx is not None:
            a.max_vals.append(mx)
        if mn is not None:
            a.min_vals.append(mn)
    out = {}
    for h, a in acc.items():
        r = a.result()
        if any(v is not None for v in r):
            out[h] = r
    return out


def evaluate_sensor(
    hourly: dict[datetime, tuple],
    window: tuple[datetime, datetime] = LAST_WEEK,
    std_min: float = 0.5,
    missing_max: float = 0.3,
) -> dict:
    """마지막 주 창에서 판정. 반환: {excluded, reason, std_7d, missing_rate_7d, valid_hours, expected_hours, last_seen}."""
    expected = int((window[1] - window[0]) / timedelta(hours=1))
    vals = [v[0] for h, v in hourly.items() if window[0] <= h < window[1] and v[0] is not None]
    valid = len(vals)
    missing_rate = round(1 - valid / expected, 4)
    std = round(statistics.stdev(vals), 3) if valid >= 2 else None
    last_seen = max((h for h, v in hourly.items() if v[0] is not None), default=None)
    reason = None
    if missing_rate > missing_max:
        reason = "too_many_missing"
    elif std is not None and std < std_min:
        reason = "flat_values"
    return {
        "excluded": reason is not None,
        "reason": reason,
        "std_7d": std,
        "missing_rate_7d": missing_rate,
        "valid_hours": valid,
        "expected_hours": expected,
        "last_seen": last_seen.isoformat() if last_seen else None,
        "flat": bool(std is not None and std < std_min),
        "window": [window[0].isoformat(), window[1].isoformat()],
    }


def read_xlsx_sensors(path: Path | None = None) -> list[dict]:
    path = XLSX if path is None else path  # 기본값을 import 때 묶지 않는다(시험·DALBIT_RAW_DIR 이 바꾼 경로를 따른다)
    common.require_raw(path)
    import warnings

    import openpyxl

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = list(wb.worksheets[0].iter_rows(values_only=True))
    hdr = [str(c or "").strip() for c in rows[0]]
    i_id = next(i for i, h in enumerate(hdr) if h.startswith("모델 시리얼"))
    i_addr = hdr.index("주소")
    i_lat, i_lon = hdr.index("위도"), hdr.index("경도")
    i_old = next((i for i, h in enumerate(hdr) if h.startswith("변경 전 시리얼(데이터")), None)
    out = []
    for r in rows[1:]:
        if not r or not r[i_id]:
            continue
        try:
            lat, lon = float(r[i_lat]), float(r[i_lon])
        except (TypeError, ValueError):
            continue
        out.append(
            {
                "id": str(r[i_id]).strip(),
                "address": (str(r[i_addr]).strip() if r[i_addr] else None),
                "lat": lat,
                "lon": lon,
                "data_alias": (str(r[i_old]).strip() if i_old is not None and r[i_old] else None),
            }
        )
    return out


def weekly_files() -> list[Path]:
    common.require_raw(SDOT_DIR)
    return sorted(SDOT_DIR.glob("S_DOT_ENV_*.csv"))


def scan_weekly(files: list[Path], wanted: set[str]) -> tuple[dict[str, list], dict]:
    """주간 CSV(cp949)를 스트리밍으로 읽어 wanted 시리얼의 (시각,최대,평균,최소) 레코드를 모은다."""
    recs: dict[str, list] = defaultdict(list)
    stats = {"files": {}, "rows_total": 0, "rows_wanted": 0, "bad_time": 0, "out_of_period": 0}
    for f in files:
        with open(f, encoding="cp949", newline="") as fh:
            rd = csv.reader(fh)
            hdr = next(rd)
            i_ser = hdr.index("시리얼")
            i_t = hdr.index("센서 시간")
            i_max, i_avg, i_min = hdr.index("최대 소음"), hdr.index("평균 소음"), hdr.index("최소 소음")
            n = nw = 0
            for row in rd:
                n += 1
                s = row[i_ser]
                if s not in wanted:
                    continue
                nw += 1
                ts = parse_time(row[i_t])
                if ts is None:
                    stats["bad_time"] += 1
                    continue
                if not (PERIOD[0] <= ts < PERIOD[1]):
                    stats["out_of_period"] += 1
                    continue
                recs[s].append((ts, parse_noise(row[i_max]), parse_noise(row[i_avg]), parse_noise(row[i_min])))
            stats["files"][f.name] = {"rows": n, "wanted_rows": nw}
            stats["rows_total"] += n
            stats["rows_wanted"] += nw
    return recs, stats


# ---------- DB ----------


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--areas", default=None, help="쉼표로 나눈 상권 id. all=기존 5곳(기본), yajang=달빛야장 6곳(yj-*), 섞어 쓸 수 있다")
    args = ap.parse_args()
    area_ids = common.parse_area_ids(args.areas, tuple(common.AREAS))

    sensors = read_xlsx_sensors()
    print(f"설치 위치 파일: {len(sensors)}대")
    log: list[str] = [f"- 설치 위치 파일(2026-03-11 기준): 센서 {len(sensors)}대"]

    with common.connect() as conn:
        with conn.cursor() as cur:
            cur.execute("create temp table _sdot_all (id text primary key, address text, geom extensions.geometry(Point, 4326), alias text) on commit drop")
            cur.executemany(
                "insert into _sdot_all values (%s, %s, extensions.st_setsrid(extensions.st_makepoint(%s, %s), 4326), %s)",
                [(s["id"], s["address"], s["lon"], s["lat"], s["data_alias"]) for s in sensors],
            )
            near = cur.execute(
                """select t.id, t.address, st_x(t.geom), st_y(t.geom), t.alias, a.id as area_id,
                          round(min(extensions.st_distance(t.geom::extensions.geography, a.geom::extensions.geography))::numeric)::int as d
                     from _sdot_all t join app.areas a
                       on extensions.st_dwithin(t.geom::extensions.geography, a.geom::extensions.geography, %s)
                    where a.id = any(%s)
                    group by t.id, t.address, t.geom, t.alias, a.id
                    order by t.id, d""",
                (RADIUS_M, area_ids),
            ).fetchall()
        by_id: dict[str, dict] = {}
        for sid, addr, lon, lat, alias, area_id, d in near:
            e = by_id.setdefault(sid, {"id": sid, "address": addr, "lon": lon, "lat": lat, "alias": alias, "areas": {}})
            e["areas"][area_id] = d
        targets = sorted(by_id.values(), key=lambda e: e["id"])
        print(f"상권 {len(area_ids)}곳 경계 {RADIUS_M}m 안 센서: {len(targets)}대")
        log.append(f"- 상권 {len(area_ids)}곳 경계 {RADIUS_M}m 안(ST_DWithin geography) 센서: {len(targets)}대 (상권별: "
                   + ", ".join(f"{a} {sum(1 for t in targets if a in t['areas'])}대" for a in area_ids) + ")")
        aliased = [t for t in targets if t["alias"]]
        if aliased:
            log.append(f"- 주의: 데이터 상 표기 이름이 다른 센서 {len(aliased)}대: " + ", ".join(f"{t['id']}→{t['alias']}" for t in aliased))

        # 시드 좌표 확인
        seed = {r[0]: (r[1], r[2]) for r in conn.execute(
            "select id, st_x(geom), st_y(geom) from app.sdot_sensors where id = any(%s)", (["V02Q1940744", "OC3CL200012"],)).fetchall()}
        for sid, (sx, sy) in (seed.items() if set(area_ids) & set(common.FIRST_AREAS) else ()):  # 시드 센서 2대는 성수·건대 것
            t = by_id.get(sid)
            if not t:
                log.append(f"- 시드 센서 {sid}: 300m 안에 없음(!)")
                continue
            dm = conn.execute(
                "select st_distance(st_setsrid(st_makepoint(%s,%s),4326)::geography, st_setsrid(st_makepoint(%s,%s),4326)::geography)",
                (sx, sy, t["lon"], t["lat"]),
            ).fetchone()[0]
            log.append(f"- 시드 센서 {sid}: 파일 좌표와 시드 좌표 차이 {dm:.3f} m")

        # 센서 upsert
        conn.cursor().executemany(
            """insert into app.sdot_sensors (id, address, geom) values (%s, %s, extensions.st_setsrid(extensions.st_makepoint(%s, %s), 4326))
               on conflict (id) do update set address = excluded.address, geom = excluded.geom""",
            [(t["id"], t["address"], t["lon"], t["lat"]) for t in targets],
        )

        # 주간 파일 스캔
        want = {t["id"] for t in targets} | {t["alias"] for t in targets if t["alias"]}
        recs, st = scan_weekly(weekly_files(), want)
        for fn, v in st["files"].items():
            print(f"  {fn}: 전체 {v['rows']:,}행, 대상 센서 {v['wanted_rows']:,}행")
        print(f"대상 행 {st['rows_wanted']:,}, 시각 형식 오류 {st['bad_time']}, 기간 밖 {st['out_of_period']}")
        log.append(
            f"- 주간 CSV 5개 합계 {st['rows_total']:,}행 중 대상 센서 행 {st['rows_wanted']:,}, 시각 형식 오류 {st['bad_time']}행, "
            f"기간(2026-11-02~12-06) 밖 {st['out_of_period']}행 → 건너뜀"
        )

        settings = conn.execute("select value from app.settings where key = 'sensor_exclusion'").fetchone()[0]
        std_min, miss_max = float(settings["std_7d_min_db"]), float(settings["missing_rate_max"])

        hourly_rows = []
        evals = {}
        for t in targets:
            r = list(recs.get(t["id"], []))
            if t["alias"] and t["alias"] != t["id"] and t["alias"] in recs and not any(
                o["id"] != t["id"] and o["alias"] == t["alias"] for o in targets
            ):
                r += recs[t["alias"]]
            h = aggregate_hourly(r)
            evals[t["id"]] = evaluate_sensor(h, LAST_WEEK, std_min, miss_max)
            for ts, (av, mx, mn) in h.items():
                hourly_rows.append((t["id"], ts, av, mx, mn))
        print(f"시간별 행 {len(hourly_rows):,}")
        with conn.cursor() as cur:
            cur.executemany(
                """insert into app.sdot_hourly (sensor_id, hour_ts, noise_avg, noise_max, noise_min, source)
                   values (%s, %s, %s, %s, %s, 'weekly_file')
                   on conflict (sensor_id, hour_ts) do update
                     set noise_avg = excluded.noise_avg, noise_max = excluded.noise_max, noise_min = excluded.noise_min, source = 'weekly_file'""",
                hourly_rows,
            )
            now = datetime.now(UTC)
            for sid, ev in evals.items():
                cur.execute(
                    "update app.sdot_sensors set excluded = %s, excluded_reason = %s, stats = %s::jsonb, evaluated_at = %s where id = %s",
                    (ev["excluded"], ev["reason"], json.dumps({k: v for k, v in ev.items() if k not in ("excluded", "reason")}), now, sid),
                )
        n_ex = sum(1 for e in evals.values() if e["excluded"])
        log.append(f"- 센서 {len(targets)}대 중 사용 {len(targets) - n_ex}대, 제외 {n_ex}대 (판정 창: 2026-11-30~12-06 168시간, std 기준 {std_min} dB, 결측 기준 {miss_max:.0%})")
        log.append(f"- 시간별 소음 적재(upsert) {len(hourly_rows):,}행")
        log.append("")
        log.append("| 센서 | 상권(거리 m) | 주소 | 유효 시간/168 | 결측률 | 표준편차(dB) | 판정 |")
        log.append("|---|---|---|---|---|---|---|")
        for t in targets:
            ev = evals[t["id"]]
            areas = ", ".join(f"{a}({d})" for a, d in t["areas"].items())
            verdict = f"제외: {ev['reason']}" if ev["excluded"] else "사용"
            log.append(f"| {t['id']} | {areas} | {t['address']} | {ev['valid_hours']} | {ev['missing_rate_7d']:.1%} | {ev['std_7d']} | {verdict} |")
        if args.dry_run:
            conn.rollback()
            print("[dry-run] 롤백")
        else:
            conn.commit()
    print("\n".join(log))
    if not args.dry_run:
        title = "3. S-DoT(load_sdot.py)" if set(area_ids) >= set(common.FIRST_AREAS) else f"3b. S-DoT — {', '.join(area_ids)}(load_sdot.py --areas)"
        common.append_log_section(title, "\n".join(log) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
