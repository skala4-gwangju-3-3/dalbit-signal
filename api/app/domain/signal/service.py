"""신호 서비스: 다시 계산(live·daily_15), 읽기(보드·공개 요약·대조)."""
from __future__ import annotations

import copy
import time
from datetime import date, datetime, timedelta
from typing import Any

from app.core import appsettings, db
from app.core.areas import visible_ids
from app.core.errors import ApiError
from app.domain.collect import service as collect_service
from app.domain.collect.freshness import freshness as calc_freshness
from app.domain.signal import board, compare, engine, inputs, pop, store
from app.domain.signal.engine import KST, night_date
from app.domain.signal.rule_v1 import WhatIf, merged_cfg

LIVE_MAX_AGE = timedelta(minutes=15)  # 저장된 live가 이보다 오래면 읽을 때 새로 계산(저장은 안 함)
RECOMPUTE_CACHE_S = 10.0  # 읽을 때 다시 계산한 결과를 (구역·밤·run)별로 이 시간 동안 재사용한다(인증 없는 공개 호출이 요청마다 계산을 돌리지 않게)
_live_cache: dict[tuple[str, date, str], tuple[float, list[dict[str, Any]], dict[str, Any]]] = {}


def clear_live_cache() -> None:
    _live_cache.clear()


async def load_cfg() -> dict[str, Any]:
    return merged_cfg(await appsettings.get("signal"))


async def recompute(run: str, target: date | None, areas: list[str] | None, *, now: datetime | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    now = now or datetime.now(KST)
    cfg = await load_cfg()
    shown = await visible_ids()  # 스위치 꺼짐이면 새 6곳은 재계산에서 빠진다(app/core/areas.py 한 곳에서 읽는다)
    area_ids = [a for a in areas if a in shown] if areas else shown
    tonight = night_date(now)
    day = target or tonight
    if run == "daily_15" and day != tonight:
        raise ApiError(409, "CONFLICT_STATE", "15시 예보는 오늘 밤 것만 고정할 수 있어요.")
    from app.domain.actions import service as actions_service

    clear_live_cache()  # 새로 저장하면 읽는 길의 10초 캐시는 낡은 값이다
    async with db.tx() as conn:
        inp = await inputs.load_inputs(conn, area_ids, cfg)
        cells = engine.compute_cells(inp, area_ids, day)
        if run == "live":
            written = await store.write_live(conn, cells, day)
            frozen = False
        else:
            written, frozen = await store.freeze_daily15(conn, cells, day, area_ids)
            await actions_service.create_for_date(conn, day)  # 15시 신호가 저장된 뒤 하루 한 번(이미 있으면 0건)
    return {"run": run, "cells_written": written, "already_frozen": frozen, "took_ms": int((time.perf_counter() - t0) * 1000)}


async def _cells_for(
    conn: Any, area_id: str, day: date, run: str, wi: WhatIf, cfg: dict[str, Any], now: datetime
) -> tuple[list[dict[str, Any]], dict[str, Any], datetime]:
    """(셀, 신선도 재료, computed_at). 가정값이면 저장 없이 계산한다."""
    tonight = night_date(now)
    stored: list[dict[str, Any]] = []
    if not wi.active:
        stored = await store.read_cells(conn, area_id, day, run)
        newest = store.newest_computed_at(stored)
        fresh_enough = newest is not None and now - newest <= LIVE_MAX_AGE
        if stored and (run == "daily_15" or fresh_enough or day < tonight):
            parts = await inputs.load_freshness_parts(conn, area_id)
            first = stored[0]
            parts["cell_fetched_at"], parts["cell_data_time"] = first["fetched_at"], first["data_time"]
            return stored, parts, newest or now
        if run == "daily_15" or day < tonight:
            parts = await inputs.load_freshness_parts(conn, area_id)
            parts["cell_fetched_at"] = parts["cell_data_time"] = None
            return [], parts, now
    ckey = (area_id, day, run)
    if not wi.active:  # 가정값 바꿔 보기는 요청마다 다르므로 캐시하지 않는다
        hit = _live_cache.get(ckey)
        if hit is not None and time.monotonic() < hit[0]:
            return copy.deepcopy(hit[1]), copy.deepcopy(hit[2]), now
    inp = await inputs.load_inputs(conn, [area_id], cfg)
    cells = engine.compute_cells(inp, [area_id], day, wi)
    a = inp.areas.get(area_id)
    parts = {
        "last_fetched_at": a.last_fetched_at if a else None,
        "data_time": a.latest["data_time"] if a and a.latest else None,
        "fail_streak": a.fail_streak if a else 0,
        "source": a.latest["source"] if a and a.latest else None,
        "cell_fetched_at": a.latest["fetched_at"] if a and a.latest else None,
        "cell_data_time": a.latest["data_time"] if a and a.latest else None,
    }
    if not wi.active:
        if len(_live_cache) > 256:  # 구역은 열두어 곳이라 평소엔 닿지 않는다. 지난 날짜 키가 쌓이지 않게만
            _live_cache.clear()
        _live_cache[ckey] = (time.monotonic() + RECOMPUTE_CACHE_S, copy.deepcopy(cells), copy.deepcopy(parts))
    return cells, parts, now


async def get_board(area_id: str, day: date | None, run: str, wi: WhatIf, *, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(KST)
    cfg = await load_cfg()
    mode = await collect_service.data_mode()
    day = day or night_date(now)
    async with db.tx() as conn:
        names = await inputs.load_area_names(conn, area_id)
        if names is None:
            raise ApiError(404, "NOT_FOUND")
        pop_fields = await pop.fields_now(conn, area_id, now)
        cells, parts, computed_at = await _cells_for(conn, area_id, day, run, wi, cfg, now)
    fresh = calc_freshness(
        mode=mode, last_fetched_at=parts["last_fetched_at"], fail_streak=parts["fail_streak"], latest_source=parts["source"], now=now
    )
    return board.build_board(
        area_id=area_id,
        area_name=names[0],
        target_date=day,
        run="live" if wi.active else run,
        cfg=cfg,
        computed_at=computed_at,
        fetched_at=parts["cell_fetched_at"] or parts["last_fetched_at"],
        data_time=parts["cell_data_time"] or parts["data_time"],
        freshness=fresh,
        what_if=wi,
        zones=names[1],
        cells=cells,
        pop_fields=pop_fields,
    )


async def get_public(area_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(KST)
    cfg = await load_cfg()
    mode = await collect_service.data_mode()
    day = night_date(now)
    async with db.tx() as conn:
        names = await inputs.load_area_names(conn, area_id)
        if names is None:
            raise ApiError(404, "NOT_FOUND")
        pop_fields = await pop.fields_now(conn, area_id, now)
        cells, parts, _ = await _cells_for(conn, area_id, day, "live", WhatIf(), cfg, now)
    fresh = calc_freshness(
        mode=mode, last_fetched_at=parts["last_fetched_at"], fail_streak=parts["fail_streak"], latest_source=parts["source"], now=now
    )
    return board.build_public(
        area_id=area_id,
        area_name=names[0],
        target_date=day,
        cfg=cfg,
        fetched_at=parts["cell_fetched_at"] or parts["last_fetched_at"],
        data_time=parts["cell_data_time"] or parts["data_time"],
        freshness=fresh,
        cells=cells,
        now_hour=now.astimezone(KST).hour,
        pop_fields=pop_fields,
    )


async def get_compare(area_id: str, day: date) -> dict[str, Any]:
    cfg = await load_cfg()
    async with db.tx() as conn:
        names = await inputs.load_area_names(conn, area_id)
        if names is None:
            raise ApiError(404, "NOT_FOUND")
        return await compare.compare(conn, area_id, day, [int(h) for h in cfg["hours"]])
