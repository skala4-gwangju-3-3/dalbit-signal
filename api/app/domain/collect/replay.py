"""시연용 재생(SPEC 6-3): 고정 자료 줄을 '지금'에 맞춰 날짜만 옮겨 저장한다.

줄 형식: {"kind": "ppltn"|"citydata", "place": "성수카페거리", "fetched_at": "2026-12-16T01:28:58+09:00", "body": {...}}
고르는 법: 같은 (kind, place)의 줄 중 수집 시각의 '시:분'이 지금 '시:분' 이하인 것 가운데 가장 늦은 줄(없으면 하루 전의 가장 늦은 줄).
옮기는 법: 일(day) 단위로만 옮겨 시각 눈금(정시 예측)이 그대로 맞는다. fetched_at은 지금으로 적는다.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.adapters import seoul

DEFAULT_REL = Path("collector/fixtures/replay/2026-12-16.jsonl")


def default_path() -> Path:
    env = os.environ.get("REPLAY_FIXTURE")
    if env:
        return Path(env)
    # api/app/domain/collect/replay.py → 저장소 루트
    return Path(__file__).resolve().parents[4] / DEFAULT_REL


def load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise seoul.SeoulError("replay_missing")
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            rec["_at"] = seoul.parse_kst(rec["fetched_at"])
        except (ValueError, KeyError):
            continue
        rows.append(rec)
    return rows


def _minute(t: datetime) -> int:
    t = t.astimezone(seoul.KST)
    return t.hour * 60 + t.minute


def pick(records: list[dict[str, Any]], kind: str, place: str, now: datetime) -> tuple[dict[str, Any], int]:
    """(고른 줄, 옮길 일 수). 후보가 없으면 SeoulError('replay_missing')."""
    cands = [r for r in records if r.get("kind") == kind and r.get("place") == place]
    if not cands:
        raise seoul.SeoulError("replay_missing")
    now_k = now.astimezone(seoul.KST)
    nm = now_k.hour * 60 + now_k.minute
    today = now_k.date()
    before = [r for r in cands if _minute(r["_at"]) <= nm]
    if before:
        rec = max(before, key=lambda r: _minute(r["_at"]))
        target = today
    else:
        rec = max(cands, key=lambda r: _minute(r["_at"]))
        target = today - timedelta(days=1)
    shift = (target - rec["_at"].astimezone(seoul.KST).date()).days
    return rec, shift


def shift_snapshot(snap: dict[str, Any], days: int, now: datetime) -> dict[str, Any]:
    d = timedelta(days=days)
    out = dict(snap)
    out["fetched_at"] = now
    out["data_time"] = snap["data_time"] + d
    out["fcst"] = [{**f, "t": seoul.kst_iso(seoul.parse_kst(f["t"]) + d)} for f in snap["fcst"]]
    w = snap.get("weather")
    if w:
        w2 = dict(w)
        if w.get("time"):
            w2["time"] = seoul.kst_iso(seoul.parse_kst(w["time"]) + d)
        w2["fcst24"] = [{**f, "dt": seoul.kst_iso(seoul.parse_kst(f["dt"]) + d)} for f in w.get("fcst24", [])]
        out["weather"] = w2
    return out


def snapshot_for(records: list[dict[str, Any]], kind: str, place: str, now: datetime) -> dict[str, Any]:
    rec, days = pick(records, kind, place, now)
    snap = seoul.parse(kind, rec["body"], rec["_at"])
    return shift_snapshot(snap, days, now)
