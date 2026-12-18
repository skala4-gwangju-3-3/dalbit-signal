"""내부 경로: AI 분류 대기 건 챙기기(Supabase Cron이 1분마다 부른다), 웹 푸시 보내기(20초마다, 보낼 것이 있을 때만), 민원인 회신 메일 보내기(1분마다, 보낼 것이 있을 때만)."""
from __future__ import annotations

from fastapi import APIRouter

from app.core.auth import InternalOnly
from app.core.http import json_response

router = APIRouter()


@router.post("/api/internal/reports/classify-pending", dependencies=[InternalOnly])
async def classify_pending():
    from app.domain.ai import pipeline

    return json_response(await pipeline.classify_pending(20))


@router.post("/api/internal/push/dispatch", dependencies=[InternalOnly])
async def push_dispatch():
    from app.domain.push import service as push

    return json_response(await push.dispatch(budget_s=20.0))


@router.post("/api/internal/mail/dispatch", dependencies=[InternalOnly])
async def mail_dispatch():
    from app.domain.mail import service as mail

    return json_response(await mail.dispatch(budget_s=18.0))
