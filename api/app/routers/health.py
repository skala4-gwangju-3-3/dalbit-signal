from datetime import UTC, datetime

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core import config, db

router = APIRouter()


@router.get("/api/health")
async def health() -> JSONResponse:
    """상태 확인. DB는 select 1 한 번(풀러 6543)."""
    db_ok = True
    try:
        async with db.tx(api_role=False) as conn:
            await conn.execute("select 1")
    except Exception:  # 세부는 숨긴다(계약: 세부 값 숨김)
        db_ok = False
    body = {
        "status": "ok" if db_ok else "down",
        # 0단계 뼈대: 수집기·예약 작업·AI는 아직 없다. 구현 전이라는 사실을 그대로 보인다.
        "checks": {"db": "ok" if db_ok else "fail", "ai": "mock", "collector": "stale", "cron": "unknown"},
        "version": config.version(),
        "region": config.region(),
        "server_time": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if db_ok:
        body["status"] = "degraded"  # collector·cron 미구현 → 일부 저하(계약 200)
    return JSONResponse(body, status_code=200 if db_ok else 503, headers={"Cache-Control": "no-store"})
