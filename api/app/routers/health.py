from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core import config, db, ratelimit
from app.core.http import iso
from app.routers.ops import ai_mode

router = APIRouter()
HTTP_WINDOW_MIN = 15  # 최근 내부 호출 응답을 보는 구간
HTTP_MIN_SAMPLE = 3  # 응답이 이만큼 모였는데 2xx 가 하나도 없으면 호출이 막힌 것으로 본다(1~2건은 우연으로 본다)
HEALTH_IP_PER_MIN = 120  # IP 당 분당 상한(감시·대시보드 한 곳이 쓰기엔 넉넉하고, 요청마다 DB 집계를 돌리는 반복 호출은 막는다)


def cron_verdict(last_run_at: datetime | None, last_status: str | None, http_total: int, http_ok: int, purge_failed: bool, now: datetime) -> str:
    """ok | stale | unknown. pg_cron 이 SQL 을 끝냈어도(net.http_post 는 줄만 세우고 끝난다) 내부 호출이 계속 비-2xx 면 stale 이다(A-04). 개인정보 정리 작업 실패도 stale."""
    if last_run_at is None:
        return "unknown"
    if now - last_run_at >= timedelta(minutes=10) or last_status != "succeeded":
        return "stale"
    if purge_failed or (http_total >= HTTP_MIN_SAMPLE and http_ok == 0):
        return "stale"
    return "ok"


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
                    http_total = http_ok = 0
                    purge_failed = False
                    await conn.execute("savepoint cron_health")
                    try:  # 내부 호출 결과·정리 작업 상태를 못 읽어도(0108 전 DB 등) 기존 판정은 유지한다
                        cur = await conn.execute("select http_total, http_ok, purge_failed from app.cron_health(%s)", (HTTP_WINDOW_MIN,))
                        h = await cur.fetchone() or {}
                        http_total, http_ok, purge_failed = int(h.get("http_total") or 0), int(h.get("http_ok") or 0), bool(h.get("purge_failed"))
                    except Exception:  # noqa: BLE001
                        await conn.execute("rollback to savepoint cron_health")
                    cron = cron_verdict(c["last_run_at"], c["last_status"], http_total, http_ok, purge_failed, now)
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
