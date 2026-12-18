"""예방 조치: 내 가게의 오늘 할 일, 이행 기록."""
from __future__ import annotations

from datetime import UTC, datetime
from datetime import date as Date
from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core import db
from app.core.auth import Principal, require_roles
from app.domain.actions import service
from app.domain.signal.engine import night_date

router = APIRouter()
NO_STORE = {"Cache-Control": "private, no-store"}

STAFF3 = require_roles("merchant", "duty", "ops")


@router.get("/api/v1/actions")
async def list_actions(date: Date | None = None, preview: bool = False, p: Principal = STAFF3) -> JSONResponse:
    day = date or night_date(datetime.now(UTC))
    if preview and await service.demo_enabled():
        if p.store_id is None:
            items: list[dict] = []  # type: ignore[type-arg]
        else:
            async with db.tx() as conn:
                items = await service.preview_items(conn, p.store_id)
        return JSONResponse({"date": day.isoformat(), "items": items, "assumed": True}, headers=NO_STORE)
    if p.store_id is None:  # 가게에 속하지 않은 계정(당번·운영)은 내 가게가 없다
        return JSONResponse({"date": day.isoformat(), "items": [], "assumed": False}, headers=NO_STORE)
    async with db.tx() as conn:
        items = await service.list_for_store(conn, p.store_id, day)
        if not items and p.read_only:  # 둘러보기는 오늘 할 일을 새로 만들지 않는다(GET 이 쓰지 않게)
            if await service.demo_enabled():
                items = await service.preview_items(conn, p.store_id)
                return JSONResponse({"date": day.isoformat(), "items": items, "assumed": True}, headers=NO_STORE)
        elif not items:
            cur = await conn.execute("select zone_id from app.stores where id = %s", (p.store_id,))
            row = await cur.fetchone()
            if row is not None and await service.create_for_date(conn, day, row["zone_id"]):
                items = await service.list_for_store(conn, p.store_id, day)
    return JSONResponse({"date": day.isoformat(), "items": items, "assumed": False}, headers=NO_STORE)


@router.post("/api/v1/actions/{aid}/done")
async def mark_action_done(aid: UUID, p: Principal = STAFF3) -> JSONResponse:
    async with db.tx() as conn:
        item = await service.mark_done(conn, str(aid), p.store_id, p.user_id)
    return JSONResponse(item, headers=NO_STORE)
