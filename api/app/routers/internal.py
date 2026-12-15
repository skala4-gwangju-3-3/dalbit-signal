"""내부 경로: AI 분류 대기 건 챙기기(Supabase Cron이 1분마다 부른다)."""
from __future__ import annotations

from fastapi import APIRouter

from app.core.auth import InternalOnly
from app.core.http import json_response

router = APIRouter()


@router.post("/api/internal/reports/classify-pending", dependencies=[InternalOnly])
async def classify_pending():
    from app.domain.ai import pipeline

    return json_response(await pipeline.classify_pending(20))
