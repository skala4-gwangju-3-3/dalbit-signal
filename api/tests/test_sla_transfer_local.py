"""B3: 24시간 자동 이관과 기한 알림의 핵심 경로 — 실제 DB 함수(app.sla_tick·v_report_state·demo_age)를 로컬 DB에서 돈다.
모두 한 트랜잭션 안에서 만들고 롤백한다(남는 것 없음). DB 가 없으면(DATABASE_URL 이 로컬이 아니면) 건너뛴다.
기존 test_sla.py 가 기본 경로를 덮고, 여기는 경계값(23:59/24:00)·알림 단계(20시간·23시간)·이관 목록(API)·시연 시간 이동을 덮는다.
"""
from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row

from app.core import appsettings, auth, db
from app.main import app
from tests.conftest import needs_db, session_dsn

pytestmark = needs_db
CROCK = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
BASE = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)  # 실제 신고와 섞이지 않게 먼 미래 시각


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    c = psycopg.connect(session_dsn(), row_factory=dict_row)
    yield c
    c.rollback()
    c.close()


def _report(c: psycopg.Connection, status: str = "assigned", demo: bool = False, test: bool = False) -> str:
    code = "SS2-" + "".join(secrets.choice(CROCK) for _ in range(4))
    return str(c.execute(
        "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, created_at,"
        " ack_due_at, action_due_at, reply_due_at, is_demo_case, is_test)"
        " select %s, 'SS-2', 'seongsu-cafe', 'B3 시험', 'noise', 'normal', 'noise', 'normal', %s::app.report_status, %s,"
        " d.ack_due, d.action_due, d.reply_due, %s, %s from app.due_times(%s, 'normal') d returning id",
        (code, status, BASE, demo, test, BASE),
    ).fetchone()["id"])


def _status(c: psycopg.Connection, rid: str) -> str:
    return c.execute("select status::text s from app.reports where id = %s", (rid,)).fetchone()["s"]


def _n(c: psycopg.Connection, rid: str, kind: str, role: str) -> int:
    return c.execute("select count(*)::int n from app.notifications where report_id = %s and kind = %s and target_role = %s and voided_at is null", (rid, kind, role)).fetchone()["n"]


def test_escalation_boundary_is_exactly_24h_after_report(conn):
    rid = _report(conn)
    due = conn.execute("select reply_due_at d from app.reports where id = %s", (rid,)).fetchone()["d"]
    assert due - BASE == timedelta(hours=24)  # 회신 기한 = 접수 + 24시간
    conn.execute("select app.sla_tick(%s, %s)", (rid, BASE + timedelta(hours=23, minutes=59)))
    assert _status(conn, rid) == "assigned"  # 23:59 — 아직 이관 아님
    conn.execute("select app.sla_tick(%s, %s)", (rid, due))
    assert _status(conn, rid) == "assigned"  # 정확히 24:00 — 기한을 '넘어야' 이관
    conn.execute("select app.sla_tick(%s, %s)", (rid, due + timedelta(seconds=1)))
    assert _status(conn, rid) == "escalated"
    assert conn.execute("select escalated_at e from app.reports where id = %s", (rid,)).fetchone()["e"] is not None
    # 다시 돌려도 이관은 한 번(알림·기록이 늘지 않는다)
    conn.execute("select app.sla_tick(%s, %s)", (rid, due + timedelta(minutes=5)))
    assert _n(conn, rid, "escalated", "gu") == 1 and _n(conn, rid, "escalated", "ops") == 1
    assert conn.execute("select count(*)::int n from app.report_events where report_id = %s and type = 'auto_escalated'", (rid,)).fetchone()["n"] == 1


def test_reply_due_alerts_come_in_stages_4h_then_1h_once_each(conn):
    rid = _report(conn)
    t = lambda **k: BASE + timedelta(**k)  # noqa: E731
    conn.execute("select app.sla_tick(%s, %s)", (rid, t(hours=19, minutes=59)))
    assert _n(conn, rid, "reply_due_4h", "duty") == 0 and _n(conn, rid, "reply_due_1h", "duty") == 0
    conn.execute("select app.sla_tick(%s, %s)", (rid, t(hours=20, minutes=1)))
    conn.execute("select app.sla_tick(%s, %s)", (rid, t(hours=20, minutes=30)))  # 두 번 돌려도 한 번
    assert _n(conn, rid, "reply_due_4h", "duty") == 1 and _n(conn, rid, "reply_due_1h", "duty") == 0
    conn.execute("select app.sla_tick(%s, %s)", (rid, t(hours=23, minutes=1)))
    assert _n(conn, rid, "reply_due_1h", "duty") == 1 and _status(conn, rid) == "assigned"
    # 열람·조치 기한 알림도 한 번씩(당번·운영)
    assert _n(conn, rid, "ack_overdue", "duty") == 1 and _n(conn, rid, "ack_overdue", "ops") == 1
    assert _n(conn, rid, "action_overdue", "ops") == 1 and _n(conn, rid, "action_overdue", "duty") == 1


def test_replied_or_archived_reports_are_never_escalated_or_alerted(conn):
    done = _report(conn, status="resolved")
    conn.execute("update app.reports set replied_at = created_at + interval '2 hours' where id = %s", (done,))
    old = _report(conn)
    conn.execute("update app.reports set archived_at = now() where id = %s", (old,))
    for rid in (done, old):
        conn.execute("select app.sla_tick(%s, %s)", (rid, BASE + timedelta(days=3)))
        assert _status(conn, rid) != "escalated"
        assert conn.execute("select count(*)::int n from app.notifications where report_id = %s and kind in ('reply_due_4h','reply_due_1h','escalated')", (rid,)).fetchone()["n"] == 0


@asynccontextmanager
async def _api(c: psycopg.Connection, role: str):  # noqa: ANN202
    """앱의 db.tx 를 시험 연결(미커밋)로 바꿔 끼운다 → API 가 방금 만든 행을 보고, 끝나면 롤백된다."""
    ac = await psycopg.AsyncConnection.connect(session_dsn(), row_factory=dict_row)

    @asynccontextmanager
    async def fake_tx(api_role: bool = True):  # noqa: ANN202
        yield ac

    who = auth.Principal(user_id=uuid4(), role=role, display_name="시험", store_id=None, area_ids=["seongsu-cafe", "kondae"])

    async def _auth(request):  # noqa: ANN001, ANN202
        return who

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(db, "tx", fake_tx)
        mp.setattr(auth, "authenticate", _auth)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"X-Requested-With": "dalbit-web"}) as client:
            yield client, ac
    await ac.rollback()
    await ac.close()


@pytest.mark.asyncio
async def test_after_24h_report_shows_in_transfer_list_for_gu_via_api(conn):
    del conn  # 이 시험은 비동기 연결 하나로만 한다
    async with _api(None, "gu") as (client, ac):  # type: ignore[arg-type]
        code = "SS2-" + "".join(secrets.choice(CROCK) for _ in range(4))
        rid = (await (await ac.execute(
            "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, created_at,"
            " ack_due_at, action_due_at, reply_due_at) select %s, 'SS-2', 'seongsu-cafe', 'B3 이관 목록 시험', 'noise', 'normal', 'noise', 'normal', 'assigned', %s,"
            " d.ack_due, d.action_due, d.reply_due from app.due_times(%s, 'normal') d returning id",
            (code, BASE, BASE),
        )).fetchone())["id"]
        before = (await client.get("/api/v1/reports?tab=done&limit=200")).json()
        assert code not in {i["public_code"] for i in before["items"]}  # 24시간 전: 이관 목록에 없다
        await ac.execute("select app.sla_tick(%s, %s)", (rid, BASE + timedelta(hours=24, minutes=1)))
        after = (await client.get("/api/v1/reports?tab=done&limit=200")).json()
        row = next((i for i in after["items"] if i["public_code"] == code), None)
        assert row is not None and row["status"] == "escalated"  # 24시간 경과 → 자치구 이관 목록
        det = (await client.get(f"/api/v1/reports/{rid}")).json()
        assert det["status"] == "escalated" and "auto_escalated" in [e["type"] for e in det["events"]]


@pytest.mark.asyncio
async def test_demo_age_plus_24h_escalates_only_demo_case_and_zero_restores(conn):
    del conn
    async with _api(None, "ops") as (client, ac):  # type: ignore[arg-type]
        await appsettings.get("demo", {})
        row = await (await ac.execute("select value->>'enabled' e from app.settings where key = 'demo'")).fetchone()
        if row is None or row["e"] != "true":
            pytest.skip("시연 스위치(settings.demo.enabled)가 꺼져 있다")
        demo_id = (await (await ac.execute(
            "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, ack_due_at, action_due_at, reply_due_at, is_demo_case)"
            " select 'SS2-D' || upper(substr(md5(random()::text), 1, 3)), 'SS-2', 'seongsu-cafe', 'B3 시연 건', 'noise', 'normal', 'noise', 'normal', 'assigned',"
            " d.ack_due, d.action_due, d.reply_due, true from app.due_times(now(), 'normal') d returning id"
        )).fetchone())["id"]
        plain_id = (await (await ac.execute(
            "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, ack_due_at, action_due_at, reply_due_at)"
            " select 'SS2-P' || upper(substr(md5(random()::text), 1, 3)), 'SS-2', 'seongsu-cafe', 'B3 일반 건', 'noise', 'normal', 'noise', 'normal', 'assigned',"
            " d.ack_due, d.action_due, d.reply_due from app.due_times(now(), 'normal') d returning id"
        )).fetchone())["id"]
        r = await client.post(f"/api/v1/demo/reports/{demo_id}/age", json={"minutes": 1441})
        assert r.status_code == 200 and r.json()["status"] == "escalated", r.text
        r0 = await client.post(f"/api/v1/demo/reports/{demo_id}/age", json={"minutes": 0})
        assert r0.status_code == 200 and r0.json()["status"] == "assigned"  # 되돌리기
        # 시연 건만 옮긴다(마지막에 확인: 오류로 시험 트랜잭션이 중단되므로)
        assert (await client.post(f"/api/v1/demo/reports/{plain_id}/age", json={"minutes": 1441})).status_code == 409  # 시연 건만 옮긴다
