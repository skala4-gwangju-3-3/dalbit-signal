"""DATA_MODE=replay 용 발췌 만들기: 성수·건대 하루치를 줄마다 {kind, place, fetched_at, body} 로.

citydata body 는 {"CITYDATA": {"LIVE_PPLTN_STTS": [...], "WEATHER_STTS": [...]}} 만 남긴다(전체 180KB 금지).
원본은 읽기 전용으로만 연다. 결과는 임시 파일에 쓴 뒤 바꿔 끼운다(읽는 쪽이 반쯤 쓴 파일을 보지 않게).
사용: uv run python make_replay_fixture.py [--day 2026-12-16]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import common
from load_archive import PLACE_TO_AREA, archive_files, iter_lines, parse_kst

OUT_DIR = Path(__file__).parent / "fixtures" / "replay"
MAX_BYTES = 3_000_000


def slim_citydata(body: dict) -> dict | None:
    c = body.get("CITYDATA")
    if not isinstance(c, dict):
        return None
    return {"CITYDATA": {"LIVE_PPLTN_STTS": c.get("LIVE_PPLTN_STTS") or [], "WEATHER_STTS": c.get("WEATHER_STTS") or []}}


def build(day: str, src: Path) -> list[dict]:
    out = []
    for kind, path in archive_files(src):
        if day not in path.name:
            continue
        for line in iter_lines(path):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                place = obj["place"]
                if place not in PLACE_TO_AREA:
                    continue
                parse_kst(obj["fetched_at"])
                body = slim_citydata(obj["body"]) if kind == "citydata" else obj["body"]
                if body is None:
                    continue
            except (json.JSONDecodeError, KeyError, ValueError, TypeError):
                continue
            out.append({"kind": kind, "place": place, "fetched_at": obj["fetched_at"], "body": body})
    out.sort(key=lambda r: (parse_kst(r["fetched_at"]), r["kind"], r["place"]))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-12-16")
    ap.add_argument("--src", default=str(common.ARCHIVE_DIR))
    args = ap.parse_args()
    rows = build(args.day, Path(args.src))
    text = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
    if len(text.encode("utf-8")) > MAX_BYTES:
        print(f"3MB 초과: {len(text.encode('utf-8'))} 바이트")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dst = OUT_DIR / f"{args.day}.jsonl"
    tmp = dst.with_suffix(".jsonl.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, dst)
    kinds: dict[str, int] = {}
    for r in rows:
        kinds[f"{r['kind']}/{r['place']}"] = kinds.get(f"{r['kind']}/{r['place']}", 0) + 1
    print(f"{dst} 줄 {len(rows)}, {len(text.encode('utf-8')):,} 바이트, {kinds}")
    print(f"fetched_at {rows[0]['fetched_at']} ~ {rows[-1]['fetched_at']}" if rows else "빈 결과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
