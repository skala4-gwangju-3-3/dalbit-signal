"""0108(ops)·0109(core)가 같은 함수 app.purge_ephemeral()을 다시 정의한 이음새.
번호가 뒤인 0109 판이 남으므로 0108 의 변경(체험 삭제 예외 격리, rate_limits 25시간)과 0109 의 idem 정리를 모두 해야 한다.
한 트랜잭션 안에서 하고 롤백한다. 로컬 DB 필요."""
from __future__ import annotations

import uuid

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


@needs_db
def test_purge_ephemeral_definition_is_the_0109_one():
    with psycopg.connect(session_dsn()) as conn:
        d = conn.execute("select pg_get_functiondef('app.purge_ephemeral()'::regprocedure)").fetchone()[0]  # type: ignore[index]
        assert "idem_cleared" in d and "25 hours" in d and "purge_sandbox 실패" in d
