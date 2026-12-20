"""DB 없이 도는 신뢰성 시험: DB 풀·교착 오류의 응답 코드, 설정 읽기 실패 시 낡은 값 유지, 메모리 속도 제한 정리, 평소 값에서 재생 자료 제외."""
from __future__ import annotations

import time

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors as pgerr
from psycopg_pool import PoolTimeout

from app.core import appsettings, errors, ratelimit
from app.domain.signal import inputs


def _client(exc: Exception) -> TestClient:
    app = FastAPI()
    errors.install(app)

    @app.get("/boom")
    async def boom():  # noqa: ANN202
        raise exc

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("exc", [PoolTimeout("pool"), psycopg.OperationalError("conn closed"), pgerr.DeadlockDetected("dead"), pgerr.SerializationFailure("ser")])
def test_db_pressure_errors_are_503_with_retry_after(exc):
    r = _client(exc).get("/boom")
    assert r.status_code == 503
    assert r.json()["code"] == "UPSTREAM_UNAVAILABLE"
    assert int(r.headers["Retry-After"]) >= 1


def test_other_errors_stay_500():
    r = _client(ValueError("x")).get("/boom")
    assert r.status_code == 500 and r.json()["code"] == "INTERNAL"


def test_unhandled_log_has_sqlstate_without_body(caplog):
    with caplog.at_level("ERROR", logger="dalbit"):
        _client(pgerr.DeadlockDetected("secret-sql select * from x")).get("/boom")
    msg = " ".join(r.getMessage() for r in caplog.records)
    assert "DeadlockDetected" in msg and "40P01" in msg and "/boom" in msg
    assert "secret-sql" not in msg


@pytest.mark.asyncio
async def test_settings_keep_last_good_value_when_db_fails(monkeypatch):
    monkeypatch.setitem(appsettings._cache, "data", {"signal": {"x": 1}})
    monkeypatch.setitem(appsettings._cache, "at", time.monotonic() - 1000)  # 만료

    def _fail():
        raise PoolTimeout("pool")

    monkeypatch.setattr(appsettings.db, "tx", _fail)
    assert await appsettings.load_all() == {"signal": {"x": 1}}  # 만료됐어도 실패하면 마지막 성공 값


@pytest.mark.asyncio
async def test_settings_failure_without_cache_still_raises(monkeypatch):
    monkeypatch.setitem(appsettings._cache, "data", {})
    monkeypatch.setattr(appsettings.db, "tx", lambda: (_ for _ in ()).throw(PoolTimeout("pool")))
    with pytest.raises(PoolTimeout):
        await appsettings.load_all()


def test_mem_rate_limit_eviction_keeps_active_windows(monkeypatch):
    monkeypatch.setattr(ratelimit, "_mem", {})
    assert ratelimit.mem_hit("active", 2, 60)[0]  # 1회째
    now = time.time()
    for i in range(20001):  # 지난 창 기록이 가득 찬 상태
        ratelimit._mem[f"old{i}"] = [now - 10_000, 5]
    assert ratelimit.mem_hit("other", 2, 60)[0]  # 새 키 → 정리 발동
    assert len(ratelimit._mem) < 100  # 지난 창만 지워진다
    assert ratelimit.mem_hit("active", 2, 60)[0]  # 2회째
    assert ratelimit.mem_hit("active", 2, 60)[0] is False  # 3회째: 정리로 횟수가 풀리면 안 된다(전부 지우면 풀림)


def test_history_excludes_replay_rows():
    assert "source" in inputs._HISTORY_SQL and "replay" in inputs._HISTORY_SQL
