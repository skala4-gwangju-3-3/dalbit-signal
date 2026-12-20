"""감사 트리아지 (a) L15: 인증 없는/둘러보기 호출이 요청마다 DB 집계를 돌리지 않게 IP 한도를 둔다. DB 없이 돈다."""
from __future__ import annotations

import httpx
import pytest

from app.core import db, ratelimit
from app.core.errors import ApiError
from app.main import app
from app.routers import areas, health


@pytest.fixture(autouse=True)
def _fresh_limits():
    ratelimit._mem.clear()
    yield
    ratelimit._mem.clear()


@pytest.mark.asyncio
async def test_health_rate_limited(monkeypatch):
    from contextlib import asynccontextmanager

    n = {"db": 0}

    @asynccontextmanager
    async def boom(api_role: bool = True):
        n["db"] += 1
        raise RuntimeError("no db")
        yield  # pragma: no cover

    monkeypatch.setattr(db, "tx", boom)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        codes = [(await c.get("/api/health")).status_code for _ in range(health.HEALTH_IP_PER_MIN + 5)]
    assert codes[: health.HEALTH_IP_PER_MIN] == [503] * health.HEALTH_IP_PER_MIN  # 한도 안은 그대로(DB 가 없으면 503)
    assert codes[health.HEALTH_IP_PER_MIN:] == [429] * 5
    assert n["db"] == health.HEALTH_IP_PER_MIN  # 막힌 요청은 DB 를 건드리지 않는다


@pytest.mark.asyncio
async def test_areas_rate_limited(monkeypatch):
    from uuid import uuid4

    from app.core import auth
    from app.core.auth import Principal

    async def fake_auth(request):
        return Principal(user_id=uuid4(), role="duty", display_name="시험", store_id=None, area_ids=["seongsu-cafe"])

    async def stop(_ids):
        raise ApiError(404, "NOT_FOUND")  # 한도를 통과한 요청은 여기서 멈춘다(DB 안 씀)

    monkeypatch.setattr(auth, "authenticate", fake_auth)
    monkeypatch.setattr(areas, "known_visible", stop)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        codes = [(await c.get("/api/v1/areas")).status_code for _ in range(areas.AREAS_IP_PER_MIN + 3)]
    assert codes[: areas.AREAS_IP_PER_MIN] == [404] * areas.AREAS_IP_PER_MIN and codes[areas.AREAS_IP_PER_MIN:] == [429] * 3
