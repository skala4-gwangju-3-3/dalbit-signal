"""풀러 6543(트랜잭션 모드) 접속. prepare_threshold=None, 트랜잭션마다 set local role dalbit_api.

성능 조정(측정 근거 loadtest/results/2026-12-16/tuning/):
- 풀 최대 2 → 기본 5(`DB_POOL_MAX`로 조정). Fluid compute는 한 인스턴스에 동시 요청을 모으므로 2개면 몰릴 때 연결을 기다린다.
  인스턴스 수 × 5 ≤ Supavisor 클라이언트 한도 200.
- 왕복 줄이기: 연결은 autocommit으로 두고 `begin; set local role dalbit_api`를 한 번에 보낸다(단순 질의 1회).
  전에는 BEGIN과 SET이 따로 왕복했다(트랜잭션당 왕복 1회 절약). 끝나면 commit, 예외면 rollback.
"""
import os
from contextlib import asynccontextmanager

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core import config, timing

_pool: AsyncConnectionPool | None = None
# 문 하나가 이 시간을 넘기면 DB 가 취소한다(D-09). 풀은 최대 5개 연결이라 느린 문 5개면 나머지가 모두 대기→503 이 된다.
# 근거: 운영 부하 측정에서 요청 최대 1.2초(loadtest/results/2026-12-16), 수집 외부 호출 제한 10초(docs/운영/수집_한도.md) →
#   정상 문(수 ms~1초대)의 6배쯤 여유를 두고, 풀 대기 한도(5초)보다는 길게 8초. 환경 변수 DB_STATEMENT_TIMEOUT_MS 로 1~30초 안에서 조정.
# set local 이라 이 트랜잭션에만 걸리고, 같은 문장에 붙여 보내므로 왕복이 늘지 않는다.
def _statement_timeout_ms() -> int:
    try:
        return max(1000, min(30000, int(os.environ.get("DB_STATEMENT_TIMEOUT_MS", "8000"))))
    except ValueError:
        return 8000


STATEMENT_TIMEOUT_MS = _statement_timeout_ms()
BEGIN_API = f"begin; set local role dalbit_api; set local statement_timeout = {STATEMENT_TIMEOUT_MS}"


def pool_max() -> int:
    try:
        return max(1, min(20, int(os.environ.get("DB_POOL_MAX", "5"))))
    except ValueError:
        return 5


def get_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        _pool = AsyncConnectionPool(
            config.database_url(),
            min_size=0,
            max_size=pool_max(),
            max_idle=120,
            max_lifetime=600,
            timeout=5,
            open=False,
            kwargs={"prepare_threshold": None, "row_factory": dict_row, "application_name": "dalbit-api", "autocommit": True},
        )
    return _pool


async def open_pool() -> None:
    await get_pool().open(wait=False)


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


@asynccontextmanager
async def tx(api_role: bool = True):
    """한 트랜잭션. 걸린 시간은 Server-Timing의 db로 모인다."""
    with timing.Stopwatch():
        async with get_pool().connection() as conn:  # type: AsyncConnection
            await conn.execute(BEGIN_API if api_role else "begin")
            try:
                yield conn
            except BaseException:
                try:
                    if not conn.closed:
                        await conn.execute("rollback")
                except Exception:  # noqa: BLE001  (풀이 돌려받을 때 다시 정리한다)
                    pass
                raise
            await conn.execute("commit")
