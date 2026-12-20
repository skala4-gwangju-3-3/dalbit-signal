"""L35: 익명 체험(샌드박스) 신고는 24시간 뒤 지운다 — 접수번호(SS2-XXXX) 공간과 DB 를 계속 차지하지 않게.

한 트랜잭션 안에서 만들고 롤백한다(남는 것 없음). 로컬 DB 필요(scripts/test_db_local.sh).
"""
from __future__ import annotations

import psycopg
import pytest

from tests.conftest import needs_db, session_dsn

INS = (
    "insert into app.reports (public_code, zone_id, area_id, lang, text_masked, category, urgency, rule_category, rule_urgency, ai_source, status, store_ids, "
    " ack_due_at, action_due_at, reply_due_at, is_sandbox, created_at) "
    "select %(code)s, z.id, z.area_id, 'ko', '체험 시험 글', 'noise'::app.category, 'normal'::app.urgency, 'noise'::app.category, 'normal'::app.urgency, 'rule', 'assigned', '{}'::uuid[], "
    " now() + interval '1 hour', now() + interval '2 hours', now() + interval '3 hours', %(sbx)s, now() - make_interval(hours => %(age)s) "
    "from app.zones z where z.id = 'SS-2' returning id"
)


def _make(conn: psycopg.Connection, code: str, *, sandbox: bool, age_h: int) -> str:
    rid = conn.execute(INS, {"code": code, "sbx": sandbox, "age": age_h}).fetchone()[0]  # type: ignore[index]
    if sandbox:
        conn.execute("insert into app.sandbox_sessions (report_id, token_hash, expires_at) values (%s, %s, now())", (rid, b"x" * 32))
    # 추가만 되는 기록 + 알림 + 회신
    conn.execute("insert into app.report_events (report_id, type, actor_role) values (%s, 'received', 'system')", (rid,))
    conn.execute("insert into app.notifications (report_id, kind, target_role) values (%s, 'new_report', 'duty')", (rid,))
    return str(rid)


def _exists(conn: psycopg.Connection, code: str) -> bool:
    return conn.execute("select 1 from app.reports where public_code = %s", (code,)).fetchone() is not None


@needs_db
def test_sandbox_rows_purged_after_24h():
    with psycopg.connect(session_dsn()) as conn:
        old = _make(conn, "SS2-ZZ01", sandbox=True, age_h=25)
        fresh = _make(conn, "SS2-ZZ02", sandbox=True, age_h=2)
        real = _make(conn, "SS2-ZZ03", sandbox=False, age_h=48)  # 실제 신고는 나이와 상관없이 건드리지 않는다
        assert conn.execute("select count(*) from app.report_events where report_id = %s", (old,)).fetchone()[0] > 0  # type: ignore[index]
        out = conn.execute("select app.purge_ephemeral()").fetchone()[0]  # type: ignore[index]
        assert out["sandbox_deleted"] >= 1
        assert not _exists(conn, "SS2-ZZ01"), "24시간 지난 체험 신고가 남았다"
        for tbl in ("report_events", "notifications", "sandbox_sessions"):
            assert conn.execute(f"select count(*) from app.{tbl} where report_id = %s", (old,)).fetchone()[0] == 0, tbl  # type: ignore[index]
        assert _exists(conn, "SS2-ZZ02") and _exists(conn, "SS2-ZZ03")
        assert conn.execute("select count(*) from app.report_events where report_id = %s", (real,)).fetchone()[0] > 0  # type: ignore[index]
        assert conn.execute("select count(*) from app.sandbox_sessions where report_id = %s", (fresh,)).fetchone()[0] == 1  # type: ignore[index]
        conn.rollback()


@needs_db
def test_event_log_stays_append_only_for_real_reports():
    """체험 신고 정리 때문에 실제 신고의 기록 삭제가 열리면 안 된다(플래그를 켜도 sandbox 가 아니면 막는다)."""
    with psycopg.connect(session_dsn()) as conn:
        real = _make(conn, "SS2-ZZ04", sandbox=False, age_h=48)
        conn.execute("select set_config('app.purging_sandbox', 'on', true)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("delete from app.report_events where report_id = %s", (real,))
        conn.rollback()
        real = _make(conn, "SS2-ZZ05", sandbox=False, age_h=48)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("delete from app.report_events where report_id = %s", (real,))
        conn.rollback()
