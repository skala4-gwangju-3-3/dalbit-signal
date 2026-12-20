from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core import config, db, ratelimit
from app.core.http import iso
from app.routers.ops import ai_mode

router = APIRouter()
HEALTH_IP_PER_MIN = 120  # IP 당 분당 상한(감시·대시보드 한 곳이 쓰기엔 넉넉하고, 요청마다 DB 집계를 돌리는 반복 호출은 막는다)


@router.get("/api/health")
async def health(request: Request) -> JSONResponse:
    """상태 확인(세부 값 숨김). DB 한 번에 수집기·예약 작업 상태까지 본다."""
    ratelimit.enforce_mem(request, "health", HEALTH_IP_PER_MIN, 60)
    now = datetime.now(UTC)
    db_ok = True
    collector = "stale"
    cron = "unknown"
    ai_setting: dict = {}
    try:
        async with db.tx() as conn:
            cur = await conn.execute(
                "select (select max(last_fetched_at) from app.collector_state where source = 'ppltn') as ppltn_at,"
                " (select value from app.settings where key = 'ai') as ai,"
                " (select value->>'mode' from app.settings where key = 'data_mode') as dm"
            )
            row = await cur.fetchone() or {}
            ai_setting = row.get("ai") or {}
            data_mode = config.data_mode(row.get("dm"))
            at = row.get("ppltn_at")
            if data_mode == "replay":
                collector = "replay"
            elif at is not None and now - at < timedelta(minutes=10):
                collector = "ok"
            try:
                cur = await conn.execute("select last_run_at, last_status from app.cron_status() where job = 'dalbit-collect'")
                c = await cur.fetchone()
                if c and c["last_run_at"] is not None:
                    cron = "ok" if (now - c["last_run_at"] < timedelta(minutes=10) and c["last_status"] == "succeeded") else "stale"
            except Exception:  # cron 상태를 못 읽어도 상태 확인은 돌려준다
                cron = "unknown"
    except Exception:  # 세부는 숨긴다
        db_ok = False
    mode = ai_mode(ai_setting)
    ai = "ok" if mode == "live" else ("off" if mode in ("off", "fail") else "mock")
    degraded = collector in ("stale", "fail") or cron == "stale"
    body = {
        "status": "down" if not db_ok else ("degraded" if degraded else "ok"),
        "checks": {"db": "ok" if db_ok else "fail", "ai": ai, "collector": collector, "cron": cron},
        "version": config.version(),
        "region": config.region(),
        "server_time": iso(now),
    }
    return JSONResponse(body, status_code=200 if db_ok else 503, headers={"Cache-Control": "no-store"})
