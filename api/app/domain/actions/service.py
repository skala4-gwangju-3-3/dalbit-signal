"""예방 조치 저장·조회·이행 기록."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from psycopg import AsyncConnection

from app.core import appsettings
from app.core.errors import ApiError
from app.domain.actions import rules


def api_item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "zone_id": row["zone_id"],
        "hour": row["hour"],
        "level": row["level"],
        "text": row["text"],
        "due_time": row["due_time"].strftime("%H:%M") if hasattr(row["due_time"], "strftime") else str(row["due_time"])[:5],
        "done_at": row["done_at"].isoformat() if row["done_at"] else None,
        "assumed": False,
    }


async def create_for_date(conn: AsyncConnection[Any], day: date, zone_id: str | None = None) -> int:
    """그날 15시 고정 신호로 가게별 할 일을 만든다(이미 있으면 건너뜀: unique store_id+signal_id+text). 시도한 행 수."""
    cur = await conn.execute(
        "select s.id as signal_id, s.zone_id, s.hour, s.level::text as level, s.score::float as score, z.residential_adjacency::text as adj,"
        " st.id as store_id from app.signals s join app.zones z on z.id = s.zone_id join app.stores st on st.zone_id = z.id and st.active"
        " where s.run = 'daily_15' and s.target_date = %s and s.level <> 'green' and (%s::text is null or s.zone_id = %s)"
        " order by s.zone_id, s.hour",
        (day, zone_id, zone_id),
    )
    by_zone: dict[str, list[dict[str, Any]]] = {}
    for r in await cur.fetchall():
        by_zone.setdefault(r["zone_id"], []).append(r)
    params: list[tuple[Any, ...]] = []
    for rows in by_zone.values():
        # 한 구역에서 가장 높은 칸 하나를 근거로 쓴다(신호 칸마다 중복 지시가 쏟아지지 않게)
        sig_rows = sorted({r["hour"]: r for r in rows}.values(), key=lambda r: (r["hour"] < 6, r["hour"]))  # 밤 순서(18시→05시)
        best = rules.worst_signal(sig_rows)
        if best is None:
            continue
        specs = rules.actions_for(best["level"], best["adj"])
        for r in rows:
            if r["hour"] != best["hour"]:
                continue
            for sp in specs:
                params.append((best["signal_id"], r["store_id"], best["zone_id"], day, best["hour"], best["level"], sp.text, sp.due_time))
    if not params:
        return 0
    async with conn.cursor() as c2:
        await c2.executemany(
            "insert into app.actions (signal_id, store_id, zone_id, target_date, hour, level, text, due_time) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (store_id, signal_id, text) do nothing",
            params,
        )
    return len(params)


async def list_for_store(conn: AsyncConnection[Any], store_id: Any, day: date) -> list[dict[str, Any]]:
    cur = await conn.execute(
        "select id, zone_id, hour::int as hour, level::text as level, text, due_time, done_at from app.actions "
        "where store_id = %s and target_date = %s order by due_time, text",
        (store_id, day),
    )
    return [api_item(r) for r in await cur.fetchall()]


async def preview_items(conn: AsyncConnection[Any], store_id: Any) -> list[dict[str, Any]]:
    """저장 없이 가정(노랑) 신호로 만든 할 일. 주택가 거리는 구역의 실제 값을 쓴다(맞닿음이 아니면 목록이 빈다). id는 null."""
    cur = await conn.execute(
        "select s.zone_id, z.residential_adjacency::text as adj from app.stores s join app.zones z on z.id = s.zone_id where s.id = %s",
        (store_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return []
    return [
        {
            "id": None,
            "zone_id": row["zone_id"],
            "hour": rules.PREVIEW_HOUR,
            "level": rules.PREVIEW_LEVEL,
            "text": sp.text,
            "due_time": sp.due_time,
            "done_at": None,
            "assumed": True,
        }
        for sp in rules.actions_for(rules.PREVIEW_LEVEL, row["adj"])
    ]


async def demo_enabled() -> bool:
    v = await appsettings.get("demo")
    return bool(isinstance(v, dict) and v.get("enabled"))


async def mark_done(conn: AsyncConnection[Any], aid: str, store_id: Any, user_id: Any) -> dict[str, Any]:
    cur = await conn.execute("select id, store_id, done_at from app.actions where id = %s", (aid,))
    row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    if store_id is None or row["store_id"] != store_id:
        raise ApiError(403, "FORBIDDEN")
    if row["done_at"] is not None:
        raise ApiError(409, "ALREADY_DONE")
    cur = await conn.execute(
        "update app.actions set done_at = now(), done_by = %s where id = %s and done_at is null "
        "returning id, zone_id, hour::int as hour, level::text as level, text, due_time, done_at",
        (user_id, aid),
    )
    upd = await cur.fetchone()
    if upd is None:  # 동시에 다른 요청이 먼저 눌렀다
        raise ApiError(409, "ALREADY_DONE")
    return api_item(upd)


def today_night(now: datetime) -> date:
    from app.domain.signal.engine import night_date

    return night_date(now)
