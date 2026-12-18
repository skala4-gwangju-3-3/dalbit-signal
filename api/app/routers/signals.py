"""신호 경로: 공개 요약, 직원 보드(가정 바꿔 보기 포함), 예보 대 실제."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.core.areas import AreaId, ensure_visible, is_visible
from app.core.auth import Principal, require_roles
from app.core.errors import ApiError
from app.domain.signal import service
from app.domain.signal.rule_v1 import WhatIf

router = APIRouter()
PUBLIC_SHORT = "public, max-age=30, s-maxage=60, stale-while-revalidate=300"
PRIVATE_SHORT = "private, max-age=30"
Congest = Literal["여유", "보통", "약간 붐빔", "붐빔"]

STAFF = require_roles("merchant", "duty", "ops", "gu")


@router.get("/api/v1/public/signal")
async def get_public_signal(area: str) -> JSONResponse:
    if not await is_visible(area):
        raise ApiError(404, "NOT_FOUND")
    body = await service.get_public(area)
    return JSONResponse(body, headers={"Cache-Control": PUBLIC_SHORT})


@router.get("/api/v1/signals")
async def get_signal_board(
    area: AreaId,
    date: date | None = None,
    run: Literal["daily_15", "live"] = "live",
    wi_congest: Annotated[Congest | None, Query()] = None,
    wi_temp_c: Annotated[float | None, Query(ge=-30, le=45)] = None,
    wi_precip: bool | None = None,
    p: Principal = STAFF,
) -> JSONResponse:
    await ensure_visible(area)
    wi = WhatIf(congest=wi_congest, temp_c=wi_temp_c, precip=wi_precip)
    body = await service.get_board(area, date, run, wi)
    return JSONResponse(body, headers={"Cache-Control": PRIVATE_SHORT})


@router.get("/api/v1/signals/compare")
async def get_signal_compare(area: AreaId, date: date, p: Principal = STAFF) -> JSONResponse:
    await ensure_visible(area)
    body = await service.get_compare(area, date)
    return JSONResponse(body, headers={"Cache-Control": "private, no-store"})
