"""반복 지점: 계약 기준(같은 구역·유형 7일 안 3건 이상, 많은 순 최대 5곳). DB 없이 SQL·창 계산을 확인한다."""
from __future__ import annotations

import asyncio

import pytest
from datetime import UTC, datetime, timedelta
from typing import Any

from app.routers import metrics


class _Cur:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    async def fetchall(self) -> list[Any]:
        return self.rows

    async def fetchone(self) -> Any:
        return self.rows[0] if self.rows else None


class _Conn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def execute(self, sql: str, prm: Any = None) -> _Cur:
        self.calls.append((sql, prm))
        if "group by" in sql:
            return _Cur([])
        return _Cur([{k: 0 for k in ("received", "processed_num", "ack_den", "ack_num", "action_den", "action_num", "reply_den",
                                     "reply_num", "escalated", "synthetic_count", "first_reply_n", "den", "num")} | {"p50": None, "p90": None}])


def test_hotspot_sql_needs_three_in_seven_days():
    sql = metrics.HOTSPOT_SQL
    assert "having count(*) >= 3" in sql and "limit 5" in sql and "order by count desc" in sql
    assert "group by 1, 2, 3" in sql and "r.created_at >= %s" in sql


@pytest.fixture(autouse=True)
def _no_settings(monkeypatch):
    async def get(key, default=None):
        return default

    monkeypatch.setattr(metrics.appsettings, "get", get)


def test_hotspots_empty_and_window_is_last_7_days():
    conn = _Conn()
    to = datetime(2026, 12, 19, tzinfo=UTC)
    out = asyncio.run(metrics.compute_summary(conn, to - timedelta(days=15), to, True))
    assert out["hotspots"] == []
    (sql, prm), = [c for c in conn.calls if c[0] is metrics.HOTSPOT_SQL]
    assert prm[-1] == to - timedelta(days=7)


def test_hotspots_window_not_wider_than_selected_range():
    conn = _Conn()
    to = datetime(2026, 12, 19, tzinfo=UTC)
    frm = to - timedelta(days=2)
    asyncio.run(metrics.compute_summary(conn, frm, to, True))
    (_, prm), = [c for c in conn.calls if c[0] is metrics.HOTSPOT_SQL]
    assert prm[-1] == frm
