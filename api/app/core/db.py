"""풀러 6543(트랜잭션 모드) 접속. prepare_threshold=None, 풀 최대 2, 트랜잭션마다 set local role dalbit_api."""
from contextlib import asynccontextmanager

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core import config, timing

_pool: AsyncConnectionPool | None = None


def get_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        _pool = AsyncConnectionPool(
            config.database_url(),
            min_size=0,
            max_size=2,
            max_idle=120,
            max_lifetime=600,
            timeout=5,
            open=False,
            kwargs={"prepare_threshold": None, "row_factory": dict_row, "application_name": "dalbit-api"},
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
            async with conn.transaction():
                if api_role:
                    await conn.execute("set local role dalbit_api")
                yield conn
