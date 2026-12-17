"""운영 상태(수집·예약 작업·AI 모드와 비용). ops 전용."""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Request

from app.core import appsettings, db
from app.core.areas import AREA_ORDER
from app.core.auth import Principal, require_roles
from app.core.http import PRIVATE_NO_STORE, iso, json_response
from app.core.ratelimit import blocked_mem_count

router = APIRouter()

# 소스별 '오래됨' 기준(분). 서울 인구 5분 주기라 10분, 통합 30분 주기라 45분, 센서는 파일 자료.
STALE_MIN = {"ppltn": 10, "citydata": 45, "sdot": None, "kma": 240}


def freshness(source: str, last_fetched: datetime | None, fail_streak: int, data_mode: str, now: datetime) -> str:
    if last_fetched is None:
        return "stale" if source == "sdot" else "missing"
    if source == "sdot":
        return "stale"
    if data_mode == "replay":
        return "replay"
    limit = STALE_MIN.get(source) or 10
    if fail_streak >= 2 or now - last_fetched > timedelta(minutes=limit):
        return "stale"
    return "fresh"


def ai_mode(settings_ai: dict[str, Any]) -> str:
    m = os.environ.get("AI_MODE") or settings_ai.get("mode", "mock")
    return m if m in ("live", "recorded", "mock", "fail") else "off"


@router.get("/api/v1/ops/status")
async def get_ops_status(request: Request, p: Principal = require_roles("ops")):
    s = await appsettings.load_all()
    data_mode = os.environ.get("DATA_MODE") or s.get("data_mode") or "live"
    now = datetime.now(UTC)
    async with db.tx() as conn:
        cur = await conn.execute("select source, area_id, last_fetched_at, last_data_time, fail_streak from app.collector_state")
        states = {(r["source"], r["area_id"]): r for r in await cur.fetchall()}
        cur = await conn.execute("select id from app.areas order by array_position(%s::text[], id) nulls last, id", (AREA_ORDER,))
        areas = [r["id"] for r in await cur.fetchall()]
        cur = await conn.execute("select job, last_run_at, last_status from app.cron_status()")
        cron = [{"job": r["job"], "last_run_at": iso(r["last_run_at"]), "last_status": r["last_status"]} for r in await cur.fetchall()]
        cur = await conn.execute(
            "select count(*)::int as calls, coalesce(sum(cost_usd), 0)::float as cost,"
            " count(*) filter (where cache_hit)::int as hits, count(*) filter (where not ok)::int as fallback"
            " from app.ai_calls where env = 'prod'"  # 시험(ci·dev) 호출은 빼고 운영 호출만 센다(일일 상한도 prod 기준)
            " and created_at >= date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul'"
        )
        ai = await cur.fetchone() or {}
    collector: list[dict[str, Any]] = []
    for source in ("ppltn", "citydata"):
        for aid in areas:
            st = states.get((source, aid))
            lf = st["last_fetched_at"] if st else None
            collector.append({
                "source": source, "area_id": aid, "last_fetched_at": iso(lf), "last_data_time": iso(st["last_data_time"]) if st else None,
                "freshness": freshness(source, lf, st["fail_streak"] if st else 0, data_mode, now), "fail_streak": st["fail_streak"] if st else 0,
            })
    for source in ("sdot", "kma"):
        st = states.get((source, "-"))
        lf = st["last_fetched_at"] if st else None
        collector.append({
            "source": source, "area_id": None, "last_fetched_at": iso(lf), "last_data_time": iso(st["last_data_time"]) if st else None,
            "freshness": freshness(source, lf, st["fail_streak"] if st else 0, data_mode, now), "fail_streak": st["fail_streak"] if st else 0,
        })
    budget = s.get("ai_budget") or {}
    cap = float(budget.get("prod_daily_cap_usd", 0.5))
    env_cap = os.environ.get("AI_DAILY_CAP_USD")
    if env_cap:
        cap = min(cap, float(env_cap))
    rl = s.get("rate_limit") or {}
    body = {
        "collector": collector,
        "cron": cron,
        "ai": {
            "mode": ai_mode(s.get("ai") or {}), "today_calls": ai.get("calls", 0), "today_cost_usd": round(float(ai.get("cost", 0)), 6),
            "cap_usd": cap, "cache_hits_today": ai.get("hits", 0), "fallback_today": ai.get("fallback", 0),
        },
        "rate_limit": {"profile": rl.get("profile", "normal") if rl.get("profile") in ("normal", "demo") else "normal", "blocked_10m": blocked_mem_count()},
        "demo_mode": bool((s.get("demo") or {}).get("enabled")),
        "poll_scale": min(max(float((s.get("poll") or {}).get("scale", 1)), 1), 5),
        "server_time": iso(now),
    }
    return json_response(body, cache=PRIVATE_NO_STORE)
