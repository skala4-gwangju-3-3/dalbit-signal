"""12/20 3차 보완(Fable A-09~A-15) staff 갈래. DB 없이 도는 단위 시험. DB 시험은 test_fa_staff_db.py."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.core.areas import AREA_IDS, known_strict
from app.routers import metrics
from tests.test_hotspots import _Conn


@pytest.fixture(autouse=True)
def _no_settings(monkeypatch):
    async def get(key, default=None):
        return default

    monkeypatch.setattr(metrics.appsettings, "get", get)


def test_known_visible_strict_has_no_fallback():
    from app.core.areas import known_visible_strict

    assert asyncio.run(known_visible_strict([])) == []
    assert asyncio.run(known_visible_strict(None)) == []
    assert asyncio.run(known_visible_strict(["nowhere"])) == []
    assert asyncio.run(known_visible_strict([AREA_IDS[1], AREA_IDS[0]])) == known_strict([AREA_IDS[1], AREA_IDS[0]])


def test_action_completion_excludes_day_after_period():
    """A-15: 기간 끝(배타) 시각이 12/4 00:00 KST 이면 마지막 날은 12/3 이다."""
    conn = _Conn()
    frm = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)  # 12/1 00:00 KST
    end = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)  # 12/4 00:00 KST(배타)
    asyncio.run(metrics.compute_summary(conn, frm, end, True, False, None))
    sql, prm = next((s, p) for s, p in conn.calls if "app.actions" in s)
    assert str(prm[0]) == "2026-12-01" and str(prm[1]) == "2026-12-03", prm


def test_action_completion_open_ended_now_keeps_today():
    """to 가 한밤중이 아닌 '지금+1분' 이면 오늘 할 일은 그대로 센다."""
    conn = _Conn()
    to = datetime(2026, 12, 20, 3, 30, tzinfo=UTC)  # 12/20 12:30 KST
    asyncio.run(metrics.compute_summary(conn, datetime(2026, 12, 5, 3, 30, tzinfo=UTC), to, True, False, None))
    _, prm = next((s, p) for s, p in conn.calls if "app.actions" in s)
    assert str(prm[1]) == "2026-12-20"


class _Stop(Exception):
    """잠금 두 개를 본 뒤 시험이 일부러 끊는 신호. 다른 예외는 삼키지 않고 그대로 시험을 실패시킨다."""


def test_group_reply_locks_whole_group_in_id_order_first(monkeypatch):
    """A-10: 자기 신고를 먼저 잠그면 같은 묶음의 두 건을 동시에 승인할 때 교착한다. 첫 잠금이 묶음 전체 `order by id` 여야 한다."""
    import uuid

    from app.core import auth, db
    from app.routers import staff_reports as sr

    seen: list[str] = []
    rid = uuid.uuid4()

    class Cur:
        async def fetchone(self):
            return {"id": rid, "group_id": None, "area_id": "seongsu-cafe", "status": "resolved", "store_ids": [], "lang": "ko"}

        async def fetchall(self):
            return [{"id": rid}]

    class Conn:
        async def execute(self, sql, prm=None):
            seen.append(sql)
            if sum("for update" in s for s in seen) >= 2:  # 묶음 잠금(첫째)과 자기 행 잠금(둘째)까지 확인했으면 끝낸다
                raise _Stop
            return Cur()

    class Tx:
        async def __aenter__(self):
            return Conn()

        async def __aexit__(self, *a):
            return False

    p = auth.Principal(user_id=uuid.uuid4(), role="ops", display_name="x")
    body = sr.ReplyRequest(text="조치를 마쳤어요 이용해 주셔서 감사해요", text_ko="조치를 마쳤어요 이용해 주셔서 감사해요", kind="final")
    monkeypatch.setattr(db, "tx", lambda: Tx())
    monkeypatch.setattr(sr, "rate_staff", lambda *a, **k: None)
    with pytest.raises(_Stop):  # 다른 예외(코드 오류)는 여기서 그대로 시험 실패가 된다
        asyncio.run(sr.approve_reply(rid, body, None, p))
    locks = [s for s in seen if "for update" in s]
    assert len(locks) == 2, seen
    assert "order by" in locks[0] and "group_id" in locks[0], locks[0]
