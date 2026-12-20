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


# 하루 호출 수 집계 조건. provider 를 부르지 않은 행(캐시 적중·예산/차단기 거절)은 세지 않는다(0106 의 app.ai_budget_ok 와 같다).
COUNTED_CALLS_SQL = "not cache_hit and coalesce(error_code, '') not in ('budget', 'breaker')"

LOW_PRIORITY_SHARE = 0.6  # 리포트 문장 같은 낮은 우선순위 호출은 상한의 60%까지만. 나머지 40%는 신고 분류·회신 초안 몫


def low_priority_share() -> float:
    try:
        v = float(os.environ.get("AI_LOW_PRIORITY_SHARE", LOW_PRIORITY_SHARE))
    except ValueError:
        return LOW_PRIORITY_SHARE
    return min(max(v, 0.0), 1.0)


def low_priority_allows(spent: float, calls: int, est_usd: float, cap_usd: float, max_calls: int | None, share: float) -> bool:
    """낮은 우선순위 호출 허용 여부(순수 함수). 돈과 호출 수 모두 상한의 share 안이어야 한다."""
    if spent + est_usd > cap_usd * share:
        return False
    return max_calls is None or calls < max_calls * share


async def ok_low_priority(env: str, est_usd: float) -> bool:
    """리포트 문장용. 상한의 일부(low_priority_share)만 쓴다 → 상한에 가까워지면 신고 분류보다 먼저 멈춘다(규칙 문장으로 대체).
    그 안이면 보통 상한(ok)도 확인한다."""
    share = low_priority_share()
    cfg = await appsettings.get("ai_budget", {}) or {}
    async with db.tx() as conn:
        if env == "prod":
            cap = min(env_daily_cap(), float(cfg.get("prod_daily_cap_usd", env_daily_cap())))
            max_calls: int | None = int(cfg.get("prod_daily_max_calls", 2000))
            cur = await conn.execute(
                "select coalesce(sum(cost_usd), 0)::float8 as spent, (count(*) filter (where " + COUNTED_CALLS_SQL + "))::int as n from app.ai_calls where env = 'prod' "
                "and created_at >= date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul'"
            )
        else:
            cap = float(cfg.get("dev_total_cap_usd", 5.0))
            max_calls = None
            cur = await conn.execute("select coalesce(sum(cost_usd), 0)::float8 as spent, (count(*) filter (where " + COUNTED_CALLS_SQL + "))::int as n from app.ai_calls where env <> 'prod'")
        row = await cur.fetchone()
    if row is None or not low_priority_allows(float(row["spent"]), int(row["n"]), est_usd, cap, max_calls, share):
        return False
    return await ok(env, est_usd)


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
