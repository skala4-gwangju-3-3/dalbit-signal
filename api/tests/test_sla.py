"""기한 계산·기한 점검 시험(실제 Supabase, 모두 트랜잭션 안에서 만들고 롤백한다 — 남는 것 없음)."""
from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import timedelta

import psycopg
import pytest

from tests.conftest import needs_db, session_dsn

pytestmark = needs_db
CROCK = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    c = psycopg.connect(session_dsn())
    yield c
    c.rollback()
    c.close()


def make_report(conn: psycopg.Connection, created: str, urgency: str = "normal", status: str = "assigned", demo: bool = False, shift: int = 0) -> str:
    code = "SS2-" + "".join(secrets.choice(CROCK) for _ in range(4))
    row = conn.execute(
        "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, created_at,"
        " ack_due_at, action_due_at, reply_due_at, is_test, is_demo_case, demo_shift_min)"
        " select %s, 'SS-2', 'seongsu-cafe', '시험', 'noise', %s::app.urgency, 'noise', %s::app.urgency, %s::app.report_status, %s::timestamptz,"
        " d.ack_due, d.action_due, d.reply_due, true, %s, %s from app.due_times(%s::timestamptz, %s::app.urgency) d returning id",
        (code, urgency, urgency, status, created, demo, shift, created, urgency),
    ).fetchone()
    assert row is not None
    return str(row[0])


def test_due_times_normal_and_urgent(conn):
    n = conn.execute("select * from app.due_times('2026-12-16 21:00+09', 'normal')").fetchone()
    u = conn.execute("select * from app.due_times('2026-12-16 21:00+09', 'urgent')").fetchone()
    low = conn.execute("select * from app.due_times('2026-12-16 21:00+09', 'low')").fetchone()
    assert n[0] - conn.execute("select '2026-12-16 21:00+09'::timestamptz").fetchone()[0] == timedelta(minutes=30)  # type: ignore[index]
    assert (n[1] - n[0]) == timedelta(minutes=90) and (n[2] - n[1]) == timedelta(hours=24) - timedelta(minutes=120)
    assert u[0] < n[0] and u[1] < n[1] and u[2] == n[2]  # 긴급은 열람·조치가 짧고 회신은 같다
    assert low == n  # 낮음은 보통과 같다


def test_night_rule_counts_from_nine_when_enabled(conn):
    conn.execute("update app.settings set value = jsonb_set(value, '{enabled}', 'true') where key = 'night_rule'")
    on = conn.execute("select ack_due, reply_due from app.due_times('2026-12-17 02:00+09', 'normal')").fetchone()
    conn.execute("update app.settings set value = jsonb_set(value, '{enabled}', 'false') where key = 'night_rule'")
    off = conn.execute("select ack_due, reply_due from app.due_times('2026-12-17 02:00+09', 'normal')").fetchone()
    assert on[0].astimezone().isoformat() and on[0] == conn.execute("select '2026-12-17 09:30+09'::timestamptz").fetchone()[0]  # type: ignore[index]
    assert off[0] == conn.execute("select '2026-12-17 02:30+09'::timestamptz").fetchone()[0]  # type: ignore[index]
    assert on[1] == off[1]  # 회신 기한은 언제나 접수 + 24시간


def count_notifs(conn, rid: str, kind: str, role: str | None = None) -> int:
    q = "select count(*) from app.notifications where report_id = %s and kind = %s and voided_at is null"
    if role is None:
        return conn.execute(q, (rid, kind)).fetchone()[0]  # type: ignore[index]
    return conn.execute(q + " and target_role = %s", (rid, kind, role)).fetchone()[0]  # type: ignore[index]


def test_sla_tick_notifies_once_and_escalates_after_24h(conn):
    rid = make_report(conn, "2026-12-16 21:00+09")
    base = conn.execute("select '2026-12-16 21:00+09'::timestamptz").fetchone()[0]  # type: ignore[index]
    conn.execute("select app.sla_tick(%s, %s)", (rid, base + timedelta(minutes=29)))
    assert count_notifs(conn, rid, "ack_overdue") == 0
    conn.execute("select app.sla_tick(%s, %s)", (rid, base + timedelta(minutes=31)))
    conn.execute("select app.sla_tick(%s, %s)", (rid, base + timedelta(minutes=32)))  # 두 번 돌려도 대상마다 1건
    # P10(0093): 열람 기한 지남은 당번과 운영 둘 다에게(대상마다 한 줄)
    assert count_notifs(conn, rid, "ack_overdue", "duty") == 1 and count_notifs(conn, rid, "ack_overdue", "ops") == 1
    assert count_notifs(conn, rid, "ack_overdue") == 2
    conn.execute("select app.sla_tick(%s, %s)", (rid, base + timedelta(hours=24, minutes=1)))
    st = conn.execute("select status::text from app.reports where id = %s", (rid,)).fetchone()[0]  # type: ignore[index]
    assert st == "escalated" and count_notifs(conn, rid, "escalated", "gu") == 1 and count_notifs(conn, rid, "escalated", "ops") == 1
    ev = [r[0] for r in conn.execute("select type from app.report_events where report_id = %s", (rid,))]
    assert "auto_escalated" in ev


def test_replied_report_is_not_escalated(conn):
    rid = make_report(conn, "2026-12-16 21:00+09", status="resolved")
    conn.execute("update app.reports set replied_at = created_at + interval '1 hour' where id = %s", (rid,))
    base = conn.execute("select '2026-12-16 21:00+09'::timestamptz").fetchone()[0]  # type: ignore[index]
    conn.execute("select app.sla_tick(%s, %s)", (rid, base + timedelta(hours=30)))
    assert conn.execute("select status::text from app.reports where id = %s", (rid,)).fetchone()[0] == "resolved"  # type: ignore[index]


def test_demo_shift_only_moves_that_report(conn):
    now = conn.execute("select now()").fetchone()[0]  # type: ignore[index]
    shifted = make_report(conn, now.isoformat(), demo=True, shift=1441)
    normal = make_report(conn, now.isoformat())
    conn.execute("select app.sla_tick(%s)", (shifted,))
    conn.execute("select app.sla_tick(%s)", (normal,))
    assert conn.execute("select status::text from app.reports where id = %s", (shifted,)).fetchone()[0] == "escalated"  # type: ignore[index]
    assert conn.execute("select status::text from app.reports where id = %s", (normal,)).fetchone()[0] == "assigned"  # type: ignore[index]
    # 읽을 때 계산(v_report_state): 스케줄러 없이도 같은 판단
    eff = conn.execute("select effective_status::text from app.v_report_state where id = %s", (normal,)).fetchone()[0]  # type: ignore[index]
    assert eff == "assigned"


def test_effective_status_without_scheduler(conn):
    now = conn.execute("select now()").fetchone()[0]  # type: ignore[index]
    rid = make_report(conn, (now - timedelta(hours=25)).isoformat())
    eff = conn.execute("select effective_status::text, reply_remaining_s from app.v_report_state where id = %s", (rid,)).fetchone()
    assert eff[0] == "escalated" and eff[1] < 0  # type: ignore[index]


def test_status_guard_blocks_invalid_transition(conn):
    rid = make_report(conn, "2026-12-16 21:00+09", status="received")
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("update app.reports set status = 'resolved' where id = %s", (rid,))  # 열람 없이 조치
