"""시험용 환경. 비밀 파일(.env)에서 이름만 읽어 환경 변수로 올린다(값은 어디에도 찍지 않는다)."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

import pytest

# DB 접속 판단은 tests/conftest.py 한 곳에서 한다: 로컬 DB(DATABASE_URL=127.0.0.1…)일 때만, 운영은 ALLOW_PROD_DB_TESTS=1 일 때만.
from tests.conftest import HAVE_DB, needs_data, needs_db, session_dsn  # noqa: E402,F401


def dsn(port: int) -> str:
    return session_dsn(port)


@pytest.fixture
def real_db(monkeypatch):  # noqa: ANN001, ANN201
    """앱 연결 풀을 진짜 DB(풀러 6543)로 향하게 한다(test_app.py가 가짜 주소를 심어 두기 때문)."""
    from app.core import db

    monkeypatch.setenv("DATABASE_URL", dsn(6543))
    monkeypatch.setattr(db, "_pool", None)
    yield


@asynccontextmanager
async def rollback_conn():  # noqa: ANN201
    """직접 연 연결(세션 풀러 5432). 안에서 쓴 것은 끝에서 전부 롤백한다(daily_15는 한 번 쓰면 못 지우기 때문)."""
    import psycopg
    from psycopg.rows import dict_row

    conn = await psycopg.AsyncConnection.connect(dsn(5432), row_factory=dict_row, prepare_threshold=None)
    try:
        await conn.execute("set local role dalbit_api")
        yield conn
    finally:
        await conn.rollback()
        await conn.close()


STORE_SS2 = "a0000000-0000-4000-8000-000000000016"  # 시드 가게 SS-2(구역 id 순 KD-1~4가 01~12, SS-1이 13~15, SS-2가 16~18)
STORE_SS1 = "a0000000-0000-4000-8000-000000000013"


def principal(role: str, store_id: str | None = None):  # noqa: ANN201
    from uuid import UUID, uuid4

    from app.core.auth import Principal

    return Principal(user_id=uuid4(), role=role, display_name="시험", store_id=UUID(store_id) if store_id else None, area_ids=["seongsu-cafe", "kondae"])


@asynccontextmanager
async def client_in_tx(monkeypatch, who=None):  # noqa: ANN001, ANN201
    """(ASGI 클라이언트, 롤백 연결). 앱의 db.tx를 롤백 연결로 바꾸고, who가 있으면 토큰 검증만 건너뛰고 그 직원으로 로그인한 것으로 한다.

    역할 검사(require_roles)는 실제 의존성이 그대로 한다. 바꾼 것은 블록이 끝나면 모두 되돌린다(monkeypatch 인자는 호환용).
    """
    import httpx

    from app.core import auth, db
    from app.main import app

    async with rollback_conn() as conn:

        @asynccontextmanager
        async def fake_tx(api_role: bool = True):  # noqa: ANN202
            yield conn

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(db, "tx", fake_tx)
            if who is not None:

                async def _auth(request):  # noqa: ANN001, ANN202
                    return who

                mp.setattr(auth, "authenticate", _auth)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                yield client, conn
