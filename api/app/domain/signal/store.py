"""신호 저장·읽기. 쓰기 함수는 연결(conn)을 인자로 받는다 → 시험은 직접 연 연결의 트랜잭션 안에서 쓰고 롤백한다.

주의: `app.signals`의 run='daily_15' 행은 UPDATE·DELETE 트리거가 막는다(15시 고정 예보). 한 번 저장하면 지울 수 없다.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.domain.signal.rule_v1 import RULE_VERSION

_INSERT_COLS = (
    "area_id, zone_id, target_date, hour, run, level, score, components, weather_multiplier, reason, rule_version, forecast_basis,"
    " typical_days, noise_basis, sensors_used, sensors_excluded, fetched_at, data_time"
)
_INSERT_VALUES = "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s"


def _row(cell: dict[str, Any], target_date: date, run: str) -> tuple[Any, ...]:
    comps = dict(cell["components"])
    comps["weather"] = cell["weather_multiplier"]  # 날씨 곱의 근거 문장도 같이 저장(응답에서 다시 꺼낸다)
    return (
        cell["area_id"],
        cell["zone_id"],
        target_date,
        cell["hour"],
        run,
        cell["level"],
        cell["score"],
        Jsonb(comps),
        cell["weather_multiplier"]["value"],
        cell["reason"],
        RULE_VERSION,
        cell["forecast_basis"],
        cell["typical_days"],
        cell["noise_basis"],
        Jsonb(cell["sensors_used"]),
        cell["sensors_excluded"],
        cell["fetched_at"],
        cell["data_time"],
    )


async def write_live(conn: AsyncConnection[Any], cells: list[dict[str, Any]], target_date: date) -> int:
    """run='live' 행을 (zone_id, target_date, hour, run) 기준으로 덮어쓴다. 쓴 행 수."""
    if not cells:
        return 0
    sql = (
        f"insert into app.signals ({_INSERT_COLS}) values ({_INSERT_VALUES}) "
        "on conflict (zone_id, target_date, hour, run) do update set level = excluded.level, score = excluded.score,"
        " components = excluded.components, weather_multiplier = excluded.weather_multiplier, reason = excluded.reason,"
        " rule_version = excluded.rule_version, forecast_basis = excluded.forecast_basis, typical_days = excluded.typical_days,"
        " noise_basis = excluded.noise_basis, sensors_used = excluded.sensors_used, sensors_excluded = excluded.sensors_excluded,"
        " fetched_at = excluded.fetched_at, data_time = excluded.data_time, computed_at = now()"
    )
    async with conn.cursor() as cur:
        await cur.executemany(sql, [_row(c, target_date, "live") for c in cells])
    return len(cells)


async def freeze_daily15(
    conn: AsyncConnection[Any], cells: list[dict[str, Any]], target_date: date, area_ids: list[str]
) -> tuple[int, bool]:
    """15시 고정 저장. 이미 있는 상권은 쓰지 않는다. (쓴 행 수, already_frozen).

    already_frozen = 요청한 상권이 모두 이미 고정돼 있어 아무것도 쓰지 않았을 때 True.
    """
    cur = await conn.execute(
        "select area_id, count(*)::int as n from app.signals where run = 'daily_15' and target_date = %s and area_id = any(%s) group by area_id",
        (target_date, area_ids),
    )
    frozen = {r["area_id"] for r in await cur.fetchall()}
    todo = [c for c in cells if c["area_id"] not in frozen]
    if not todo:
        return 0, True
    sql = f"insert into app.signals ({_INSERT_COLS}) values ({_INSERT_VALUES}) on conflict (zone_id, target_date, hour, run) do nothing"
    written = 0
    async with conn.cursor() as c2:
        await c2.executemany(sql, [_row(c, target_date, "daily_15") for c in todo])
        written = c2.rowcount if c2.rowcount and c2.rowcount > 0 else len(todo)
    return written, False


_READ_SQL = """
select id, zone_id, hour, level::text as level, score::float as score, components, weather_multiplier::float as weather_multiplier, reason,
       forecast_basis, typical_days, noise_basis, sensors_used, sensors_excluded, fetched_at, data_time, computed_at
  from app.signals
 where area_id = %s and target_date = %s and run = %s::app.signal_run
 order by zone_id, hour
"""


def row_to_cell(row: dict[str, Any]) -> dict[str, Any]:
    comps = dict(row["components"])
    weather = comps.pop("weather", {}) or {}
    return {
        "zone_id": row["zone_id"],
        "area_id": None,
        "hour": row["hour"],
        "level": row["level"],
        "score": row["score"],
        "components": comps,
        "weather_multiplier": {"value": row["weather_multiplier"], "input": weather.get("input", "")},
        "reason": row["reason"],
        "forecast_basis": row["forecast_basis"],
        "typical_days": row["typical_days"],
        "noise_basis": row["noise_basis"],
        "sensors_used": row["sensors_used"] or [],
        "sensors_excluded": row["sensors_excluded"],
        "fetched_at": row["fetched_at"],
        "data_time": row["data_time"],
        "signal_id": row["id"],
        "computed_at": row["computed_at"],
    }


async def read_cells(conn: AsyncConnection[Any], area_id: str, target_date: date, run: str) -> list[dict[str, Any]]:
    cur = await conn.execute(_READ_SQL, (area_id, target_date, run))
    return [row_to_cell(r) for r in await cur.fetchall()]


def newest_computed_at(cells: list[dict[str, Any]]) -> datetime | None:
    vals = [c["computed_at"] for c in cells if c.get("computed_at") is not None]
    return max(vals) if vals else None
