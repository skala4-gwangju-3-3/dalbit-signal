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


async def _areas_codes(monkeypatch, who: list[tuple[object, bool]]) -> list[int]:
    """who = [(user_id, read_only)] 순서대로 같은 IP 에서 GET /api/v1/areas 를 부른다. 한도를 통과한 요청은 404 로 멈춘다(DB 안 씀)."""
    from app.core import auth
    from app.core.auth import Principal

    seq = iter(who)

    async def fake_auth(request):
        uid, ro = next(seq)
        return Principal(user_id=uid, role="duty", display_name="시험", store_id=None, area_ids=["seongsu-cafe"], read_only=ro)  # type: ignore[arg-type]

    async def stop(_ids):
        raise ApiError(404, "NOT_FOUND")

    monkeypatch.setattr(auth, "authenticate", fake_auth)
    monkeypatch.setattr(areas, "known_visible", stop)
    monkeypatch.setattr(areas, "known_visible_strict", stop)  # 당번은 맡은 상권만(L02)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        return [(await c.get("/api/v1/areas")).status_code for _ in who]


@pytest.mark.asyncio
async def test_areas_rate_limited_per_staff_account(monkeypatch):
    """직원은 계정 단위로 센다: 같은 계정이 한도를 넘으면 429."""
    from uuid import uuid4

    me = uuid4()
    codes = await _areas_codes(monkeypatch, [(me, False)] * (areas.AREAS_IP_PER_MIN + 3))
    assert codes[: areas.AREAS_IP_PER_MIN] == [404] * areas.AREAS_IP_PER_MIN and codes[areas.AREAS_IP_PER_MIN:] == [429] * 3


@pytest.mark.asyncio
async def test_areas_guest_flood_does_not_block_staff_same_ip(monkeypatch):
    """같은 NAT 의 둘러보기(guest)가 IP 한도를 다 써도 로그인한 직원의 지도 호출은 막히지 않는다. guest 는 IP 로 계속 묶인다."""
    from uuid import uuid4

    guests = [(uuid4(), True) for _ in range(areas.AREAS_IP_PER_MIN + 2)]  # guest 는 id 를 새로 받아도 IP 로 센다
    staff = uuid4()
    codes = await _areas_codes(monkeypatch, [*guests, (staff, False), (staff, False)])
    assert codes[areas.AREAS_IP_PER_MIN : areas.AREAS_IP_PER_MIN + 2] == [429, 429]  # guest 는 막힘
    assert codes[-2:] == [404, 404]  # 직원은 한도 안
