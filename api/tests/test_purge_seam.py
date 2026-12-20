"""0108(ops)·0109(core)가 같은 함수 app.purge_ephemeral()을 다시 정의한 이음새.
번호가 뒤인 0109 판이 남으므로 0108 의 변경(체험 삭제 예외 격리, rate_limits 25시간)과 0109 의 idem 정리를 모두 해야 한다.
한 트랜잭션 안에서 하고 롤백한다. 로컬 DB 필요."""
from __future__ import annotations

import uuid
from pathlib import Path

import psycopg

from tests.conftest import needs_db, session_dsn

_INS = (
    "insert into app.reports (public_code, zone_id, area_id, lang, text_masked, category, urgency, rule_category, rule_urgency, ai_source, status, store_ids, "
    " ack_due_at, action_due_at, reply_due_at, is_test, idempotency_key, idem_body_hash, created_at) "
    "select %(code)s, z.id, z.area_id, 'ko', '이음새 시험', 'noise'::app.category, 'normal'::app.urgency, 'noise'::app.category, 'normal'::app.urgency, 'rule', 'assigned', '{}'::uuid[], "
    " now() + interval '1 hour', now() + interval '2 hours', now() + interval '3 hours', true, %(k)s, %(h)s, now() - interval '25 hours' "
    "from app.zones z where z.id = 'SS-2'"
)


@needs_db
def test_purge_ephemeral_has_0108_and_0109_behaviour_together():
    with psycopg.connect(session_dsn()) as conn:
        conn.execute("delete from app.rate_limits where key like 'zz-seam-%'")
        conn.execute(
            "insert into app.rate_limits (key, window_s, window_start, count) values "
            "('zz-seam-26h', 86400, now() - interval '26 hours', 1), ('zz-seam-20h', 86400, now() - interval '20 hours', 1)"
        )
        conn.execute(_INS, {"code": "SS2-ZS01", "k": uuid.uuid4(), "h": b"s" * 32})
        # 체험 삭제가 터져도(0108) 나머지(rate_limits 25시간, idem 정리 0109)는 끝나야 한다
        conn.execute(
            "create or replace function app.purge_sandbox(p_hours integer default 24) returns integer "
            "language plpgsql as $$ begin raise exception 'boom'; end $$"
        )
        out = conn.execute("select app.purge_ephemeral()").fetchone()[0]  # type: ignore[index]
        assert out["sandbox_deleted"] == -1
        assert out["idem_cleared"] >= 1
        keys = {r[0] for r in conn.execute("select key from app.rate_limits where key like 'zz-seam-%'").fetchall()}
        assert keys == {"zz-seam-20h"}
        row = conn.execute("select idempotency_key, idem_body_hash from app.reports where public_code = 'SS2-ZS01'").fetchone()
        assert row == (None, None)
        conn.rollback()


_ROLLBACK = Path(__file__).resolve().parents[2] / "supabase" / "rollback"


def _run_purge(conn: psycopg.Connection) -> dict:
    return conn.execute("select app.purge_ephemeral()").fetchone()[0]  # type: ignore[index,no-any-return]


@needs_db
def test_purge_ephemeral_after_0109_rollback_is_the_0108_one():
    """0109 롤백 직후의 실제 동작: idem 정리(idem_cleared)만 빠지고 0108 의 격리·25시간은 그대로다. 한 트랜잭션에서 하고 롤백한다."""
    with psycopg.connect(session_dsn()) as conn:
        assert "idem_cleared" in _run_purge(conn)  # 지금(0109 판)
        conn.execute("delete from app.rate_limits where key like 'zz-seam-%'")
        conn.execute(
            "insert into app.rate_limits (key, window_s, window_start, count) values "
            "('zz-seam-26h', 86400, now() - interval '26 hours', 1), ('zz-seam-24h', 86400, now() - interval '24 hours', 1)"
        )
        conn.execute(_INS, {"code": "SS2-ZS02", "k": uuid.uuid4(), "h": b"s" * 32})
        conn.execute((_ROLLBACK / "0109_idem_hash_purge_down.sql").read_text(encoding="utf-8"))
        out = _run_purge(conn)
        assert "idem_cleared" not in out and out["sandbox_deleted"] >= 0
        row = conn.execute("select idempotency_key is not null from app.reports where public_code = 'SS2-ZS02'").fetchone()
        assert row == (True,), "0109 롤백 뒤에는 24시간 지난 재전송 키를 더는 비우지 않는다"
        keys = {r[0] for r in conn.execute("select key from app.rate_limits where key like 'zz-seam-%'").fetchall()}
        assert keys == {"zz-seam-24h"}, "0108 의 25시간 보관은 롤백 뒤에도 유지"
        conn.rollback()


@needs_db
def test_purge_ephemeral_after_both_rollbacks_is_the_0107_one():
    """0109·0108 롤백을 번호 내림차순으로 적용하면 0107 판(2일 보관, 격리 없음)이다."""
    with psycopg.connect(session_dsn()) as conn:
        for f in ("0109_idem_hash_purge_down.sql", "0108_ops_cron_health_down.sql"):
            conn.execute((_ROLLBACK / f).read_text(encoding="utf-8"))
        conn.execute("delete from app.rate_limits where key like 'zz-seam-%'")
        conn.execute("insert into app.rate_limits (key, window_s, window_start, count) values ('zz-seam-30h', 86400, now() - interval '30 hours', 1)")
        out = _run_purge(conn)
        assert set(out) == {"device_hash_cleared", "rate_limits_deleted", "sandbox_deleted", "devices_expired"}
        assert conn.execute("select count(*) from app.rate_limits where key = 'zz-seam-30h'").fetchone() == (1,), "0107 판은 2일 보관"
        conn.rollback()


@needs_db
def test_reapplying_0108_after_0109_loses_idem_cleared_so_the_header_says_apply_in_number_order():
    """0109 뒤에 0108 만 다시 적용하면 idem 정리가 오류 없이 사라진다(0108 판이 덮는다). 그래서 0109 머리말은 '번호순으로 적용할 때'만 약속한다."""
    mig = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
    with psycopg.connect(session_dsn()) as conn:
        conn.execute((mig / "0108_ops_cron_health.sql").read_text(encoding="utf-8"))
        assert "idem_cleared" not in _run_purge(conn)
        conn.execute((mig / "0109_idem_hash_purge.sql").read_text(encoding="utf-8"))
        assert "idem_cleared" in _run_purge(conn)
        conn.rollback()
    head = (mig / "0109_idem_hash_purge.sql").read_text(encoding="utf-8")
    assert "어느 순서로 몇 번" not in head and "번호순" in head
