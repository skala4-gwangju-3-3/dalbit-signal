"""예보 대 실제. 15시에 고정한 그 시각 인구 예측과 그 시각 실제 수집 혼잡도를 맞춰 본다."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from psycopg import AsyncConnection

from app.domain.signal import pop, store
from app.domain.signal.board import iso
from app.domain.signal.engine import target_datetime

TOLERANCE = timedelta(minutes=15)


def pick_actual(snaps: list[tuple[datetime, str]], t: datetime) -> str | None:
    """t에 가장 가까운(±15분) 수집분의 혼잡도. 같은 거리면 이른 쪽."""
    best: tuple[timedelta, datetime, str] | None = None
    for dt, lvl in snaps:
        d = abs(dt - t)
        if d <= TOLERANCE and (best is None or (d, dt) < (best[0], best[1])):
            best = (d, dt, lvl)
    return best[2] if best else None


def build_compare(
    area_id: str, target_date: date, hours: list[int], daily_cells: list[dict[str, Any]], snaps: list[tuple[datetime, str]]
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for h in hours:
        cs = [c for c in daily_cells if c["hour"] == h]
        if not cs:
            continue
        fc = next((c["components"]["population"].get("congest") for c in cs if c["components"]["population"].get("congest")), None)
        worst = max(cs, key=lambda c: (float(c["score"]), c["zone_id"]))
        actual = pick_actual(snaps, target_datetime(target_date, h))
        rows.append(
            {
                "hour": h,
                "forecast_congest": fc,
                "actual_congest": actual,
                "forecast_level": worst["level"],
                "match": None if (fc is None or actual is None) else fc == actual,
            }
        )
    return {
        "area_id": area_id,
        "date": target_date.isoformat(),
        "forecast_computed_at": iso(store.newest_computed_at(daily_cells)),
        "rows": rows,
        "matched": sum(1 for r in rows if r["match"] is True),
        "total": sum(1 for r in rows if r["match"] is not None),
    }


async def compare(conn: AsyncConnection[Any], area_id: str, target_date: date, hours: list[int]) -> dict[str, Any]:
    daily = await store.read_cells(conn, area_id, target_date, "daily_15")
    snaps: list[tuple[datetime, str]] = []
    src = (await pop.load_pop_info(conn, area_id)).source_id  # 빌려 쓰는 상권은 빌려 온 상권의 실제값과 맞춰 본다(평소 패턴은 실제값 없음)
    if daily and src is not None:
        lo = min(target_datetime(target_date, h) for h in hours) - TOLERANCE
        hi = max(target_datetime(target_date, h) for h in hours) + TOLERANCE
        cur = await conn.execute(
            "select data_time, congest_lvl from app.city_snapshots where area_id = %s and kind = 'ppltn' and data_time between %s and %s",
            (src, lo, hi),
        )
        snaps = [(r["data_time"], r["congest_lvl"]) for r in await cur.fetchall()]
    return build_compare(area_id, target_date, hours, daily, snaps)
