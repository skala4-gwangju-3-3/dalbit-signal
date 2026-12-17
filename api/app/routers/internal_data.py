"""내부 경로(X-Internal-Secret): 수집과 신호 다시 계산."""
from __future__ import annotations

from datetime import date as Date
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.core.areas import AreaId
from app.core.auth import InternalOnly
from app.domain.collect import service as collect_service
from app.domain.signal import service as signal_service

router = APIRouter()
NO_STORE = {"Cache-Control": "no-store"}


class CollectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[Literal["ppltn", "citydata", "sdot", "kma"]] | None = None


class RecomputeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: Literal["daily_15", "live"]
    date: Date | None = None
    areas: list[AreaId] | None = None


@router.post("/api/internal/collect", dependencies=[InternalOnly])
async def internal_collect(body: CollectRequest | None = None) -> JSONResponse:
    result = await collect_service.run(list[str](body.sources) if body and body.sources else None)
    return JSONResponse(result, headers=NO_STORE)


@router.post("/api/internal/signals/recompute", dependencies=[InternalOnly])
async def internal_recompute(body: RecomputeRequest) -> JSONResponse:
    result = await signal_service.recompute(body.run, body.date, list[str](body.areas) if body.areas else None)
    return JSONResponse(result, headers=NO_STORE)
