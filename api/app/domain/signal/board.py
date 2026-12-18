"""응답 모양 만들기(계약 SignalBoard·PublicSignal·SignalCompare). 순수 함수."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.domain.signal.rule_v1 import WhatIf

LIVE_POP: dict[str, Any] = {"pop_mode": "live", "pop_source_name": None, "pop_note": None}  # 기존 5곳

_CELL_KEYS = (
    "zone_id", "hour", "level", "score", "components", "weather_multiplier", "reason", "forecast_basis", "typical_days",
    "noise_basis", "sensors_used", "sensors_excluded",
)  # fmt: skip


def iso(t: datetime | None) -> str | None:
    return t.isoformat() if t is not None else None


def api_cell(cell: dict[str, Any]) -> dict[str, Any]:
    """저장·계산용 셀 → 계약 SignalCell(내부 키 제거)."""
    out = {k: cell[k] for k in _CELL_KEYS}
    out["components"] = {
        axis: {"score": c["score"], "weight": c["weight"], "input": c["input"]} for axis, c in cell["components"].items()
    }
    out["score"] = float(cell["score"])
    return out


def build_board(
    *,
    area_id: str,
    area_name: str,
    target_date: date,
    run: str,
    cfg: dict[str, Any],
    computed_at: datetime,
    fetched_at: datetime | None,
    data_time: datetime | None,
    freshness: str,
    what_if: WhatIf | None,
    zones: list[dict[str, str]],
    cells: list[dict[str, Any]],
    pop_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    assumed = bool(what_if and what_if.active)
    return {
        "area_id": area_id,
        "area_name": area_name,
        "date": target_date.isoformat(),
        "run": run,
        "rule_version": cfg["rule_version"],
        "weights": {k: float(cfg["weights"][k]) for k in ("population", "residential", "noise")},
        "thresholds": {"yellow": cfg["thresholds"]["yellow"], "red": cfg["thresholds"]["red"]},
        "computed_at": computed_at.isoformat(),
        "fetched_at": iso(fetched_at),
        "data_time": iso(data_time),
        "freshness": freshness,
        "assumed": assumed,
        "what_if": what_if.as_json() if assumed and what_if else None,
        "zones": zones,
        "hours": [int(h) for h in cfg["hours"]],
        "cells": [api_cell(c) for c in cells],
        **(pop_fields or LIVE_POP),
    }


def worst_by_hour(cells: list[dict[str, Any]], hours: list[int]) -> list[dict[str, Any]]:
    """시간마다 가장 높은 구역 점수(공개 요약: 상권에서 가장 붐비는 구역 기준)."""
    out = []
    for h in hours:
        cs = [c for c in cells if c["hour"] == h]
        if cs:
            out.append(max(cs, key=lambda c: (float(c["score"]), c["zone_id"])))
    return out


def pick_now_hour(now_hour: int, hours: list[int]) -> int:
    """지금 시각의 칸. 밤 시간대 밖이면 오늘 밤의 첫 칸(낮) 또는 마지막 칸(새벽 3~5시)."""
    if now_hour in hours:
        return now_hour
    return hours[-1] if now_hour < 6 else hours[0]


def build_public(
    *,
    area_id: str,
    area_name: str,
    target_date: date,
    cfg: dict[str, Any],
    fetched_at: datetime | None,
    data_time: datetime | None,
    freshness: str,
    cells: list[dict[str, Any]],
    now_hour: int,
    pop_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    hours = [int(h) for h in cfg["hours"]]
    worst = worst_by_hour(cells, hours)
    out: dict[str, Any] = {
        "area_id": area_id,
        "area_name": area_name,
        "date": target_date.isoformat(),
        "run": "live",
        "level_now": "green",
        "freshness": freshness,
        "fetched_at": iso(fetched_at),
        "data_time": iso(data_time),
        "rule_version": cfg["rule_version"],
        "hours": [{"hour": c["hour"], "level": c["level"], "score": float(c["score"])} for c in worst],
        **(pop_fields or LIVE_POP),
    }
    if worst:
        h_now = pick_now_hour(now_hour, [c["hour"] for c in worst])
        cur = next(c for c in worst if c["hour"] == h_now)
        out["level_now"] = cur["level"]
        out["reason"] = cur["reason"]
    return out
