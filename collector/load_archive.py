"""노트북 수집분(JSONL) → app.city_snapshots (source='laptop_archive'). 읽기 전용으로 연다. 멱등.

원자료(수집기가 지금도 이어 쓰는 파일이다. 수정·잠금·삭제 금지):
  <src>/ppltn/*.jsonl            한 줄 {fetched_at, place, body}, body['SeoulRtd.citydata_ppltn'][0]
  <src>/citydata/*.jsonl.gz      한 줄 {fetched_at, place, body}, body['CITYDATA']['LIVE_PPLTN_STTS'][0], ['WEATHER_STTS'][0]
운영 상권(common.AREAS: 성수카페거리·건대입구역·사당역·가로수길·창동 신경제 중심지)만 넣는다. 마지막 줄이 깨졌으면(쓰는 중) 건너뛴다.
사용: uv run python load_archive.py [--dry-run] [--src DIR] [--areas sadang,garosu,changdong | all(기본)]
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import common

KST = timezone(timedelta(hours=9))
PLACE_TO_AREA = {place: area_id for area_id, (_poi, place, _short) in common.AREAS.items()}
LEVELS = ("여유", "보통", "약간 붐빔", "붐빔")


# ---------- 순수 함수(파싱) ----------


def parse_kst(text: Any) -> datetime:
    s = str(text).strip()
    if len(s) == 12 and s.isdigit():
        return datetime.strptime(s, "%Y%m%d%H%M").replace(tzinfo=KST)
    if "T" in s or "+" in s[10:]:
        d = datetime.fromisoformat(s)
        return d.astimezone(KST) if d.tzinfo else d.replace(tzinfo=KST)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=KST)
        except ValueError:
            continue
    raise ValueError(f"시각 형식: {s!r}")


def kst_iso(t: datetime) -> str:
    t = t.astimezone(KST)
    return t.isoformat(timespec="minutes" if t.second == 0 else "seconds")


def to_int(v: Any) -> int | None:
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None


def to_num(v: Any) -> float | None:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse_live_ppltn(x: dict[str, Any]) -> dict[str, Any]:
    """LIVE_PPLTN_STTS[0] 또는 citydata_ppltn[0] → 공통 필드. 필수(혼잡도·기준 시각)가 없으면 ValueError."""
    lvl = x.get("AREA_CONGEST_LVL")
    if lvl not in LEVELS:
        raise ValueError(f"혼잡도 값: {lvl!r}")
    data_time = parse_kst(x["PPLTN_TIME"])
    fcst = []
    for f in x.get("FCST_PPLTN") or []:
        try:
            fcst.append(
                {
                    "t": kst_iso(parse_kst(f["FCST_TIME"])),
                    "lvl": f["FCST_CONGEST_LVL"],
                    "min": to_int(f.get("FCST_PPLTN_MIN")),
                    "max": to_int(f.get("FCST_PPLTN_MAX")),
                }
            )
        except (KeyError, ValueError, TypeError):
            continue
    return {
        "data_time": data_time,
        "congest_lvl": lvl,
        "ppltn_min": to_int(x.get("AREA_PPLTN_MIN")),
        "ppltn_max": to_int(x.get("AREA_PPLTN_MAX")),
        "resnt_rate": to_num(x.get("RESNT_PPLTN_RATE")),
        "fcst": fcst,
    }


def parse_weather(w: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(w, dict):
        return None
    fc = []
    for f in w.get("FCST24HOURS") or []:
        try:
            fc.append(
                {
                    "dt": kst_iso(parse_kst(f["FCST_DT"])),
                    "temp": to_num(f.get("TEMP")),
                    "rain_chance": to_int(f.get("RAIN_CHANCE")),
                    "precpt_type": f.get("PRECPT_TYPE"),
                    "sky": f.get("SKY_STTS"),
                }
            )
        except (KeyError, ValueError, TypeError):
            continue
    try:
        wt = kst_iso(parse_kst(w["WEATHER_TIME"]))
    except (KeyError, ValueError, TypeError):
        wt = None
    return {"time": wt, "temp": to_num(w.get("TEMP")), "precpt_type": w.get("PRECPT_TYPE"), "pcp_msg": w.get("PCP_MSG"), "fcst24": fc}


def result_ok(body: dict[str, Any]) -> bool:
    res = body.get("RESULT") or {}
    code = res.get("RESULT.CODE") or res.get("CODE") or res.get("resultCode")
    return code in (None, "INFO-000")


def parse_line(kind: str, obj: dict[str, Any]) -> dict[str, Any]:
    """한 줄({fetched_at, place, body}) → 적재용 dict. 실패하면 ValueError/KeyError."""
    body = obj["body"]
    if not isinstance(body, dict) or not result_ok(body):
        raise ValueError("응답 코드 이상")
    fetched_at = parse_kst(obj["fetched_at"])
    if kind == "ppltn":
        rows = body.get("SeoulRtd.citydata_ppltn")
        if not rows:
            raise ValueError("citydata_ppltn 없음")
        snap = parse_live_ppltn(rows[0])
        snap["weather"] = None
    else:
        c = body.get("CITYDATA")
        if not isinstance(c, dict):
            raise ValueError("CITYDATA 없음")
        lp = c.get("LIVE_PPLTN_STTS")
        if not lp:
            raise ValueError("LIVE_PPLTN_STTS 없음")
        snap = parse_live_ppltn(lp[0])
        ws = c.get("WEATHER_STTS")
        snap["weather"] = parse_weather(ws[0]) if ws else None
    snap["fetched_at"] = fetched_at
    snap["kind"] = kind
    return snap


# ---------- 읽기 ----------


def iter_lines(path: Path) -> Iterator[str]:
    """읽기 전용. 쓰는 중인 gz 가 끊겨 있어도(EOFError 등) 읽은 데까지만 낸다."""
    if path.suffix == ".gz":
        try:
            with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
                yield from fh
        except (EOFError, OSError, zlib.error):
            return
    else:
        with open(path, encoding="utf-8", errors="replace") as fh:
            yield from fh


def archive_files(src: Path) -> list[tuple[str, Path]]:
    out = [("ppltn", p) for p in sorted((src / "ppltn").glob("*.jsonl"))]
    out += [("citydata", p) for p in sorted((src / "citydata").glob("*.jsonl.gz"))]
    return out


@dataclass
class Stats:
    lines: int = 0
    other_place: int = 0
    broken: int = 0
    bad: int = 0
    parsed: int = 0
    inserted: int = 0
    first_fetched: datetime | None = None
    last_fetched: datetime | None = None
    per_kind_area: dict = field(default_factory=dict)


def collect(src: Path, areas: list[str] | None = None) -> tuple[list[tuple], Stats]:
    st = Stats()
    place_to_area = {p: a for p, a in PLACE_TO_AREA.items() if areas is None or a in areas}
    rows: list[tuple] = []
    for kind, path in archive_files(src):
        for line in iter_lines(path):
            line = line.strip()
            if not line:
                continue
            st.lines += 1
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                st.broken += 1
                continue
            area = place_to_area.get(obj.get("place") if isinstance(obj, dict) else None)
            if area is None:
                st.other_place += 1
                continue
            try:
                s = parse_line(kind, obj)
            except (KeyError, ValueError, TypeError, IndexError):
                st.bad += 1
                continue
            st.parsed += 1
            st.first_fetched = min(st.first_fetched or s["fetched_at"], s["fetched_at"])
            st.last_fetched = max(st.last_fetched or s["fetched_at"], s["fetched_at"])
            key = (kind, area)
            st.per_kind_area[key] = st.per_kind_area.get(key, 0) + 1
            rows.append(
                (
                    area, kind, s["fetched_at"], s["data_time"], s["congest_lvl"], s["ppltn_min"], s["ppltn_max"], s["resnt_rate"],
                    json.dumps(s["fcst"], ensure_ascii=False),
                    json.dumps(s["weather"], ensure_ascii=False) if s["weather"] is not None else None,
                )
            )
    return rows, st


INSERT_SQL = """insert into app.city_snapshots
  (area_id, kind, fetched_at, data_time, congest_lvl, ppltn_min, ppltn_max, resnt_rate, fcst, weather, source)
  values (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, 'laptop_archive')
  on conflict (area_id, kind, data_time) do nothing"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="파싱하고 DB 에 넣어 본 뒤 롤백")
    ap.add_argument("--src", default=str(common.ARCHIVE_DIR))
    ap.add_argument("--areas", default=None, help="쉼표로 나눈 상권 id(기본 all)")
    args = ap.parse_args()

    rows, st = collect(Path(args.src), common.parse_areas(args.areas, tuple(common.AREAS)))
    with common.connect() as conn:
        before = conn.execute("select count(*) from app.city_snapshots").fetchone()[0]
        with conn.cursor() as cur:
            cur.executemany(INSERT_SQL, rows)
        after = conn.execute("select count(*) from app.city_snapshots").fetchone()[0]
        st.inserted = after - before
        if args.dry_run:
            conn.rollback()
        else:
            conn.commit()
    tag = "[dry-run 롤백] " if args.dry_run else ""
    print(
        f"{tag}읽은 줄 {st.lines}, 대상 장소 파싱 성공 {st.parsed}, 다른 장소 {st.other_place}, 깨진 줄 {st.broken}, 필드 이상 {st.bad}, "
        f"넣은 줄 {st.inserted}, 이미 있어 건너뜀 {st.parsed - st.inserted}, "
        f"fetched_at {st.first_fetched and kst_iso(st.first_fetched)} ~ {st.last_fetched and kst_iso(st.last_fetched)}"
    )
    print({f"{k[0]}/{k[1]}": v for k, v in sorted(st.per_kind_area.items())})
    return 0


if __name__ == "__main__":
    sys.exit(main())
