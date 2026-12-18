"""지표 상권 필터: SQL에 상권 조건이 붙고, 맡은 상권이 아니면 거부한다. DB 없이 확인."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.auth import Principal
from app.core.errors import ApiError
from app.routers import metrics
from tests.test_hotspots import _Conn


@pytest.fixture(autouse=True)
def _no_settings(monkeypatch):
    async def get(key, default=None):
        return default

    async def visible(a):
        return a != "nowhere"

    monkeypatch.setattr(metrics.appsettings, "get", get)
    monkeypatch.setattr(metrics, "is_visible", visible)


def _run(area):
    conn = _Conn()
    to = datetime(2026, 12, 19, tzinfo=UTC)
    asyncio.run(metrics.compute_summary(conn, to - timedelta(days=15), to, True, False, area))
    return conn.calls


def test_area_condition_in_every_report_query():
    calls = _run("kondae")
    rep = [s for s, _ in calls if "from app.reports" in s]
    assert len(rep) == 6 and all("r.area_id = 'kondae'" in s for s in rep)
    assert any("area_id = 'kondae'" in s and "app.actions" in s for s, _ in calls)


def test_no_area_keeps_whole_query():
    calls = _run(None)
    assert not any("area_id" in s for s, _ in calls)


def test_bad_area_text_never_reaches_sql():
    with pytest.raises(ValueError):
        _run("x' or '1'='1")


def _call(area, areas):
    p = Principal(uuid4(), "duty", "d", None, areas)
    return asyncio.run(metrics.get_metrics_summary(None, None, None, True, area, p))


def test_area_outside_account_is_forbidden():
    with pytest.raises(ApiError) as e:
        _call("sadang", ["kondae"])
    assert e.value.status == 403


def test_unknown_area_is_422():
    with pytest.raises(ApiError) as e:
        _call("nowhere", ["nowhere"])
    assert e.value.status == 422
