"""Fable 재검토(R1·R3) api 갈래, 마이그레이션 0108·0109: R1R-04/R3R-04(체험 삭제 실패 표시) · R1R-10(updated_at 보존) · 0108 lock_timeout.
DB 시험은 한 트랜잭션 안에서 하고 롤백한다(lock_timeout 시험만 실제 두 연결). 로컬 DB 필요(scripts/test_db_local.sh).
R1R-12(시험 보강)는 test_ops_fable.py·test_fa_staff.py·test_purge_seam.py 에 있다."""
from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest

from tests.conftest import needs_db, session_dsn

REPO = Path(__file__).resolve().parents[2]
MIG = REPO / "supabase" / "migrations"

_INS = (
    "insert into app.reports (public_code, zone_id, area_id, lang, text_masked, category, urgency, rule_category, rule_urgency, ai_source, status, store_ids, "
    " ack_due_at, action_due_at, reply_due_at, is_test, idempotency_key, idem_body_hash, device_hash, created_at, updated_at) "
    "select %(code)s, z.id, z.area_id, 'ko', '갈래 시험', 'noise'::app.category, 'normal'::app.urgency, 'noise'::app.category, 'normal'::app.urgency, 'rule', 'assigned', '{}'::uuid[], "
    " now() + interval '1 hour', now() + interval '2 hours', now() + interval '3 hours', true, %(k)s, %(h)s, 'dh', now() - interval '25 hours', now() - interval '3 days' "
    "from app.zones z where z.id = 'SS-2'"
)

_BOOM = (
    "create or replace function app.purge_sandbox(p_hours integer default 24) returns integer "
    "language plpgsql as $$ begin raise exception 'boom'; end $$"
)
_OK = (
    "create or replace function app.purge_sandbox(p_hours integer default 24) returns integer "
    "language plpgsql as $$ begin return 0; end $$"
)


def _purged(conn: psycopg.Connection) -> dict[str, Any]:
    return conn.execute("select app.purge_ephemeral()").fetchone()[0]  # type: ignore[index,no-any-return]


def _health(conn: psycopg.Connection) -> bool:
    return bool(conn.execute("select purge_failed from app.cron_health(15)").fetchone()[0])  # type: ignore[index]


# ---- R1R-04 / R3R-04 ---------------------------------------------------------------------------
@needs_db
def test_sandbox_purge_failure_is_visible_to_cron_health_and_clears_on_success():
    with psycopg.connect(session_dsn()) as conn:
        notices: list[str] = []
        conn.add_notice_handler(lambda d: notices.append(d.message_primary or ""))
        conn.execute("delete from app.settings where key = 'purge_sandbox_failed'")
        conn.execute("delete from cron.job_run_details")  # 예약 기록은 모두 성공이거나 없다 → 판정 근거가 오직 우리 표시
        assert _health(conn) is False
        conn.execute(_BOOM)
        out = _purged(conn)
        assert out["sandbox_deleted"] == -1
        assert any("purge_sandbox 실패" in n for n in notices), notices  # raise warning 은 그대로
        assert _health(conn) is True, "체험 삭제가 실패했는데 헬스 purge_failed 가 꺼져 있다"
        assert _purged(conn)["sandbox_deleted"] == -1 and _health(conn) is True  # 계속 실패하면 계속 표시(덮어쓰기)
        conn.execute(_OK)
        assert _purged(conn)["sandbox_deleted"] == 0
        assert _health(conn) is False, "다음 정리가 성공하면 표시가 풀려야 한다"
        conn.rollback()


@needs_db
def test_failed_sandbox_purge_still_finishes_privacy_cleanup():
    """D-06 의 뜻: 체험 삭제가 실패해도 기기 해시·한도·재전송 키 정리는 끝난다(표시를 남기느라 롤백되면 안 된다)."""
    with psycopg.connect(session_dsn()) as conn:
        conn.execute(_INS, {"code": "SS2-ZB01", "k": uuid.uuid4(), "h": b"s" * 32})
        conn.execute(_BOOM)
        out = _purged(conn)
        assert out["sandbox_deleted"] == -1 and out["device_hash_cleared"] >= 1 and out["idem_cleared"] >= 1
        row = conn.execute("select device_hash, idempotency_key, idem_body_hash from app.reports where public_code = 'SS2-ZB01'").fetchone()
        assert row == (None, None, None)
        conn.rollback()


@needs_db
def test_marker_write_failure_does_not_stop_cleanup():
    """표시를 남기는 일이 깨져도(예: 설정 표가 잠기거나 막힘) 정리는 끝난다."""
    with psycopg.connect(session_dsn()) as conn:
        conn.execute(_INS, {"code": "SS2-ZB02", "k": uuid.uuid4(), "h": b"s" * 32})
        conn.execute(_BOOM)
        conn.execute("alter table app.settings add constraint zz_no_marker check (key <> 'purge_sandbox_failed') not valid")
        out = _purged(conn)
        assert out["sandbox_deleted"] == -1 and out["idem_cleared"] >= 1
        conn.rollback()


# ---- R1R-10 ------------------------------------------------------------------------------------
@needs_db
def test_hourly_purge_does_not_bump_updated_at():
    """직원 증분 목록은 updated_at 으로 변경분을 찾는다. 개인정보 정리(device_hash·재전송 키 비우기)가 이 값을 올리면 안 된다."""
    with psycopg.connect(session_dsn()) as conn:
        conn.execute(_INS, {"code": "SS2-ZW01", "k": uuid.uuid4(), "h": b"s" * 32})
        before = conn.execute("select updated_at from app.reports where public_code = 'SS2-ZW01'").fetchone()[0]  # type: ignore[index]
        out = _purged(conn)
        assert out["device_hash_cleared"] >= 1 and out["idem_cleared"] >= 1
        row = conn.execute("select updated_at, device_hash, idempotency_key from app.reports where public_code = 'SS2-ZW01'").fetchone()
        assert row == (before, None, None), row
        # 정리가 끝난 뒤의 보통 수정은 여전히 updated_at 을 올린다(스위치가 새지 않는다)
        conn.execute("update app.reports set text_masked = '고침' where public_code = 'SS2-ZW01'")
        assert conn.execute("select updated_at > %s from app.reports where public_code = 'SS2-ZW01'", (before,)).fetchone() == (True,)
        conn.rollback()


@needs_db
def test_0109_bulk_update_does_not_bump_updated_at():
    with psycopg.connect(session_dsn()) as conn:
        conn.execute(
            _INS.replace("now() - interval '25 hours', now() - interval '3 days'", "now() - interval '1 hour', now() - interval '3 days'"),
            {"code": "SS2-ZW02", "k": uuid.uuid4(), "h": b"s" * 32},
        )
        before = conn.execute("select updated_at from app.reports where public_code = 'SS2-ZW02'").fetchone()[0]  # type: ignore[index]
        conn.execute((MIG / "0109_idem_hash_purge.sql").read_text(encoding="utf-8"))
        row = conn.execute("select updated_at, idempotency_key, idem_body_hash from app.reports where public_code = 'SS2-ZW02'").fetchone()
        assert row == (before, None, None), row
        # V1-05: 일괄 비우기 DO 블록이 끝나면 스위치를 끈다(같은 트랜잭션에 이어지는 보통 UPDATE 는 updated_at 을 올린다)
        assert conn.execute("select current_setting('app.skip_touch', true)").fetchone() == ("off",)
        conn.execute("update app.reports set text_masked = '고침' where public_code = 'SS2-ZW02'")
        assert conn.execute("select updated_at > %s from app.reports where public_code = 'SS2-ZW02'", (before,)).fetchone() == (True,)
        conn.rollback()


# ---- 0108 lock_timeout ---------------------------------------------------------------------------
@needs_db
def test_0108_gives_up_instead_of_queueing_behind_a_long_transaction():
    """긴 트랜잭션이 notifications 를 잡고 있으면 0108 은 3초 뒤 오류로 멈춘다(무한히 기다리며 접수의 알림 INSERT 를 줄 세우지 않는다)."""
    with psycopg.connect(session_dsn(), autocommit=True) as holder, psycopg.connect(session_dsn(), autocommit=True) as ddl:
        ddl.execute("set statement_timeout = '15s'")  # 고치기 전에도 시험이 멈춰 서지 않고 실패하게 하는 안전망
        holder.execute("begin")
        holder.execute("lock table app.notifications in access exclusive mode")
        try:
            t0 = time.monotonic()
            with pytest.raises(psycopg.errors.LockNotAvailable):
                ddl.execute((MIG / "0108_ops_cron_health.sql").read_text(encoding="utf-8"))
            assert time.monotonic() - t0 < 8, "3초 제한이 없으면 무한 대기"
        finally:
            holder.execute("rollback")
        # 멈춘 뒤 다시 적용하면 된다(멱등) 그리고 세션에 제한이 남지 않는다
        for f in ("0108_ops_cron_health.sql", "0109_idem_hash_purge.sql"):  # 0108 이 purge_ephemeral 을 덮으므로 0109 로 다시 맞춘다
            ddl.execute((MIG / f).read_text(encoding="utf-8"))
        assert ddl.execute("show lock_timeout").fetchone() == ("0",)


@needs_db
def test_0108_down_gives_up_instead_of_queueing_behind_a_long_transaction():
    """V1-06: 롤백은 장애 중에 돌린다. drop index 가 notifications 를 기다리며 접수를 줄 세우지 않게 3초 뒤 멈춘다."""
    down = REPO / "supabase" / "rollback" / "0108_ops_cron_health_down.sql"
    with psycopg.connect(session_dsn(), autocommit=True) as holder, psycopg.connect(session_dsn(), autocommit=True) as ddl:
        ddl.execute("set statement_timeout = '15s'")
        holder.execute("begin")
        holder.execute("lock table app.notifications in access exclusive mode")
        try:
            t0 = time.monotonic()
            with pytest.raises(psycopg.errors.LockNotAvailable):
                ddl.execute(down.read_text(encoding="utf-8"))
            assert time.monotonic() - t0 < 8, "3초 제한이 없으면 무한 대기"
        finally:
            holder.execute("rollback")
        ddl.execute("reset statement_timeout")
        # 되돌리는 도중에 멈췄을 수 있으니 원래 상태(0108 → 0109)로 다시 맞춘다. 세션에 제한이 남지 않는다
        for f in ("0108_ops_cron_health.sql", "0109_idem_hash_purge.sql"):
            ddl.execute((MIG / f).read_text(encoding="utf-8"))
        assert ddl.execute("show lock_timeout").fetchone() == ("0",)
