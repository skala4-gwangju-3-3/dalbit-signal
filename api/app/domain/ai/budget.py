"""비용 상한. 호출 직전에 DB 함수 app.ai_budget_ok(env, 예상액)로 확인한다. 넘으면 호출하지 않는다."""
from __future__ import annotations

import os

from app.core import appsettings, db

DEFAULT_DAILY_CAP = 0.50


def env_daily_cap() -> float:
    try:
        return float(os.environ.get("AI_DAILY_CAP_USD", DEFAULT_DAILY_CAP))
    except ValueError:
        return DEFAULT_DAILY_CAP


async def ok(env: str, est_usd: float) -> bool:
    """app.ai_budget_ok + (prod면) 환경 변수 일일 상한. 둘 다 통과해야 True."""
    daily = env_daily_cap()
    if env == "prod":
        cfg = await appsettings.get("ai_budget", {}) or {}
        daily = min(daily, float(cfg.get("prod_daily_cap_usd", daily)))
        async with db.tx() as conn:
            cur = await conn.execute(
                "select app.ai_budget_ok(%s::text, %s::numeric) as ok, (select coalesce(sum(cost_usd), 0) from app.ai_calls where env = 'prod' "
                "and created_at >= date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul') as today",
                (env, est_usd),
            )
            row = await cur.fetchone()
        return bool(row and row["ok"] and float(row["today"]) + est_usd <= daily)
    async with db.tx() as conn:
        cur = await conn.execute("select app.ai_budget_ok(%s::text, %s::numeric) as ok", (env, est_usd))
        row = await cur.fetchone()
    return bool(row and row["ok"])
