"""로그인 시도 한도 경합: 한도 확인과 증가가 한 번의 원자 연산(app.rl_hit)이라 동시 요청도 한도를 못 넘긴다.
DB 없이: 메모리 가짜 rl_hit(락 하나로 원자적)로 로그인 라우트를 동시에 때린다. 실제 Postgres 경합은 DALBIT_TEST_PG 가 있을 때만."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from typing import Any

import pytest

from app.routers import auth_me


class _Cur:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row

    async def fetchone(self) -> dict[str, Any] | None:
        return self.row


class FakeDb:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.lock = asyncio.Lock()

    @asynccontextmanager
    async def tx(self):  # type: ignore[no-untyped-def]
        db = self

        class Conn:
            async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _Cur:
                await asyncio.sleep(0)  # 여기서 다른 요청에 양보: 확인-뒤-증가였다면 모두 통과했을 지점
                if "rl_hit" in sql:
                    key, _w, lim = params
                    async with db.lock:
                        db.counts[key] = db.counts.get(key, 0) + 1
                        c = db.counts[key]
                    return _Cur({"allowed": c <= lim, "retry_after_s": 0 if c <= lim else 123})
                if "update app.rate_limits" in sql:
                    async with db.lock:
                        for k in params[0]:
                            db.counts[k] = max(db.counts.get(k, 0) - 1, 0)
                    return _Cur(None)
                raise AssertionError(sql)

        yield Conn()


class _Resp:
    status_code = 400

    def json(self) -> dict[str, Any]:
        return {}


class _Client:
    upstream = 0

    async def __aenter__(self) -> _Client:
        return self

    async def __aexit__(self, *a: object) -> None:
        return None

    async def post(self, *a: Any, **k: Any) -> _Resp:
        _Client.upstream += 1
        await asyncio.sleep(0)
        return _Resp()


class _Req:
    headers: dict[str, str] = {}
    client = type("C", (), {"host": "203.0.113.9"})()
    url = type("U", (), {"scheme": "https"})()


@pytest.mark.asyncio
async def test_parallel_wrong_passwords_never_exceed_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDb()
    monkeypatch.setattr(auth_me.db, "tx", fake.tx)
    monkeypatch.setattr(auth_me.httpx, "AsyncClient", lambda **k: _Client())
    monkeypatch.setenv("SUPABASE_URL", "http://x.invalid")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "k")
    monkeypatch.setattr(auth_me, "client_ip", lambda r: "203.0.113.9")
    _Client.upstream = 0
    body = auth_me.LoginRequest(email="victim@example.com", password="wrong-password-1")
    res = await asyncio.gather(*(auth_me.login(body, _Req()) for _ in range(40)), return_exceptions=True)  # type: ignore[arg-type]
    codes = sorted(getattr(e, "status", None) or getattr(e, "status_code", 0) for e in res)
    assert codes.count(401) == auth_me.LOGIN_LIMIT, codes
    assert codes.count(429) == 40 - auth_me.LOGIN_LIMIT, codes
    assert _Client.upstream == auth_me.LOGIN_LIMIT  # 한도 밖 시도는 비밀번호 확인 서비스에 닿지도 못한다


@pytest.mark.skipif(not os.environ.get("DALBIT_TEST_PG"), reason="DALBIT_TEST_PG(rl_hit가 있는 로컬 Postgres) 없음")
def test_rl_hit_atomic_in_postgres() -> None:
    import threading

    import psycopg

    dsn = os.environ["DALBIT_TEST_PG"]
    key = "login:em:race-test"
    out: list[bool] = []
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("delete from app.rate_limits where key = %s", (key,))

    def hit() -> None:
        with psycopg.connect(dsn, autocommit=True) as c:
            out.append(bool(c.execute("select allowed from app.rl_hit(%s, 600, 5)", (key,)).fetchone()[0]))  # type: ignore[index]

    ts = [threading.Thread(target=hit) for _ in range(30)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("delete from app.rate_limits where key = %s", (key,))
    assert out.count(True) == 5
