"""둘러보기(read_only)에서 [QA시험] 신고 숨김. 직원 화면은 그대로. DB 없이 SQL·질의 확인."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.auth import Principal
from app.domain.reports import view
from app.routers import metrics


class _Cur:
    def __init__(self, rows):
        self.rows = rows

    async def fetchall(self):
        return self.rows

    async def fetchone(self):
        return self.rows[0] if self.rows else None


class FakeConn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, prm=None):
        self.calls.append((sql, prm))
        if "group by" in sql:
            return _Cur([])
        return _Cur([{k: 0 for k in ("received", "processed_num", "ack_den", "ack_num", "action_den", "action_num", "reply_den",
                                     "reply_num", "escalated", "synthetic_count", "first_reply_n", "den", "num")} | {"p50": None, "p90": None}])


def _p(read_only: bool) -> Principal:
    return Principal(user_id=uuid4(), role="ops", display_name="x", read_only=read_only)


def test_qa_hide_sql_only_for_guest():
    assert view.qa_hide_sql(_p(False)) == ""
    s = view.qa_hide_sql(_p(True))
    assert "[QA시험]" in s and "r.text_masked" in s and "coalesce" in s and "%" not in s


@pytest.fixture(autouse=True)
def _no_settings(monkeypatch):
    async def get(key, default=None):
        return default

    monkeypatch.setattr(metrics.appsettings, "get", get)


@pytest.mark.parametrize("hide", [True, False])
def test_metrics_queries_hide_qa_only_when_asked(hide):
    conn = FakeConn()
    to = datetime(2026, 12, 19, tzinfo=UTC)
    asyncio.run(metrics.compute_summary(conn, to - timedelta(days=15), to, True, hide))
    rep = [sql for sql, _ in conn.calls if "from app.reports r" in sql]
    assert len(rep) >= 6
    assert all(("[QA시험]" in q) == hide for q in rep), [q[-80:] for q in rep]
