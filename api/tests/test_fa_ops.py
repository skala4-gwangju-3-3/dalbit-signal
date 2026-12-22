"""12/20 정밀 분석 ops 갈래: 예약 호출 우회 헤더(A-01), 헬스 cron 판정(A-04), 예약 기록 정리(D-03), 푸시(A-07·A-08·D-11),
개인정보 정리 격리(D-06), 해시 보관(D-05), 문 시간 제한(D-09).

DB 시험은 한 트랜잭션 안에서 하고 롤백한다(남는 것 없음). 로컬 DB 필요(scripts/test_db_local.sh).
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import psycopg
import pytest

from app.core import db, ratelimit
from app.domain.push import service as push
from app.main import app
from app.routers import health
from tests.conftest import needs_db, session_dsn

BYPASS = "x-vercel-protection-bypass"


def _queued_headers(conn: psycopg.Connection) -> dict:
    row = conn.execute("select headers from net.http_request_queue order by id desc limit 1").fetchone()
    assert row is not None
    return {k.lower(): v for k, v in row[0].items()}


def _set_secret(conn: psycopg.Connection, name: str, value: str) -> None:
    conn.execute("delete from vault.secrets where name = %s", (name,))
    conn.execute("select vault.create_secret(%s, %s)", (value, name))


# ---- A-01 / D-01 ------------------------------------------------------------------------------
@needs_db
def test_call_internal_adds_bypass_header_only_when_secret_exists():
    with psycopg.connect(session_dsn()) as conn:
        _set_secret(conn, "dalbit_api_base", "https://example.invalid")
        _set_secret(conn, "dalbit_internal_secret", "internal-test")
        conn.execute("delete from vault.secrets where name = 'dalbit_vercel_bypass'")
        assert conn.execute("select app.call_internal('/api/internal/collect', '{}'::jsonb, 1000)").fetchone()[0] is not None  # type: ignore[index]
        h = _queued_headers(conn)
        assert BYPASS not in h, "비밀이 없으면 우회 헤더가 붙으면 안 된다(기존과 같음)"
        assert h["x-internal-secret"] == "internal-test" and h["content-type"] == "application/json"

        _set_secret(conn, "dalbit_vercel_bypass", "bypass-test")
        conn.execute("select app.call_internal('/api/internal/collect', '{}'::jsonb, 1000)")
        h = _queued_headers(conn)
        assert h[BYPASS] == "bypass-test"
        assert h["x-internal-secret"] == "internal-test"
        conn.rollback()


@needs_db
def test_call_internal_survives_failing_bypass_lookup():
    """우회 비밀 조회가 실패해도(Vault 가 없거나 읽을 수 없는 DB) 호출은 우회 헤더 없이 그대로 나간다.
    이 로컬 DB 의 Vault 는 한 행만 깨뜨릴 수 없어, 함수 정의가 읽는 표만 같은 모양의 시험용 표
    (우회 비밀 줄을 읽으면 0 나누기 오류)로 바꿔 끼워 실제로 실행한다. 한 트랜잭션 안에서 하고 롤백한다."""
    with psycopg.connect(session_dsn()) as conn:
        _set_secret(conn, "dalbit_api_base", "https://example.invalid")
        _set_secret(conn, "dalbit_internal_secret", "internal-test")
        src = conn.execute("select pg_get_functiondef('app.call_internal(text,jsonb,integer)'::regprocedure)").fetchone()[0]  # type: ignore[index]
        assert "vault.decrypted_secrets" in src
        conn.execute("create schema zz_vault_fake")
        conn.execute(
            "create view zz_vault_fake.decrypted_secrets as select name, "
            "case when name = 'dalbit_vercel_bypass' then (1 / (length(name) - length(name)))::text else decrypted_secret end as decrypted_secret "
            "from vault.decrypted_secrets"
        )
        conn.execute(src.replace("vault.decrypted_secrets", "zz_vault_fake.decrypted_secrets"))
        _set_secret(conn, "dalbit_vercel_bypass", "bypass-test")
        conn.execute("savepoint s")
        with pytest.raises(psycopg.errors.DivisionByZero):  # 시험용 표가 실제로 터진다는 확인(안 터지면 이 시험은 아무것도 보장하지 못한다)
            conn.execute("select decrypted_secret from zz_vault_fake.decrypted_secrets where name = 'dalbit_vercel_bypass'")
        conn.execute("rollback to savepoint s")
        assert conn.execute("select app.call_internal('/api/internal/collect', '{}'::jsonb, 1000)").fetchone()[0] is not None  # type: ignore[index]
        h = _queued_headers(conn)
        assert BYPASS not in h, "우회 비밀 조회가 터졌으면 헤더 없이(0005 와 같게) 나간다"
        assert h["x-internal-secret"] == "internal-test"
        conn.rollback()


# ---- A-04 / D-02 / D-03 -----------------------------------------------------------------------
def test_cron_verdict_pure():
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    recent = now - timedelta(minutes=2)
    v = health.cron_verdict
    assert v(recent, "succeeded", 0, 0, False, now) == "ok"  # 응답이 아직 없으면 기존 판정
    assert v(recent, "succeeded", 10, 10, False, now) == "ok"
    assert v(recent, "succeeded", 10, 1, False, now) == "ok"  # 하나라도 2xx 면 살아 있음
    assert v(recent, "succeeded", 10, 0, False, now) == "stale"  # 401 이 계속
    assert v(recent, "succeeded", 2, 0, False, now) == "ok"  # 표본이 너무 적으면 판단하지 않음
    assert v(recent, "succeeded", 10, 10, True, now) == "stale"  # 개인정보 정리 실패
    assert v(now - timedelta(minutes=30), "succeeded", 10, 10, False, now) == "stale"
    assert v(recent, "failed", 10, 10, False, now) == "stale"
    assert v(None, None, 10, 0, False, now) == "unknown"


@needs_db
def test_cron_health_counts_http_and_purge_failure():
    with psycopg.connect(session_dsn()) as conn:
        conn.execute("delete from net._http_response")
        for sc in (401, 401, 302, None):
            conn.execute("insert into net._http_response (id, status_code, timed_out) values ((select coalesce(max(id),0)+1 from net._http_response), %s, %s)", (sc, sc is None))
        r = conn.execute("select http_total, http_ok, purge_failed from app.cron_health(15)").fetchone()
        assert r[0] == 4 and r[1] == 0
        conn.execute("insert into net._http_response (id, status_code) values ((select max(id)+1 from net._http_response), 200)")
        assert conn.execute("select http_ok from app.cron_health(15)").fetchone()[0] == 1  # type: ignore[index]
        # 오래된 응답은 세지 않는다
        conn.execute("update net._http_response set created = now() - interval '2 hours'")
        assert conn.execute("select http_total from app.cron_health(15)").fetchone()[0] == 0  # type: ignore[index]
        # 개인정보 정리 작업의 마지막 실행이 failed 면 표시
        jid = conn.execute("select jobid from cron.job where jobname = 'dalbit-purge'").fetchone()[0]  # type: ignore[index]
        conn.execute("delete from cron.job_run_details where jobid = %s", (jid,))
        conn.execute("insert into cron.job_run_details (jobid, runid, status, start_time, end_time) values (%s, (select coalesce(max(runid), 0) + 1 from cron.job_run_details), 'failed', now() - interval '5 minutes', now() - interval '5 minutes')", (jid,))
        assert conn.execute("select purge_failed from app.cron_health(15)").fetchone()[0] is True  # type: ignore[index]
        conn.execute("insert into cron.job_run_details (jobid, runid, status, start_time, end_time) values (%s, (select coalesce(max(runid), 0) + 1 from cron.job_run_details), 'succeeded', now(), now())", (jid,))
        assert conn.execute("select purge_failed from app.cron_health(15)").fetchone()[0] is False  # 마지막 실행이 성공이면 해제  # type: ignore[index]
        conn.rollback()


@needs_db
def test_cron_history_purge_job_and_function():
    with psycopg.connect(session_dsn()) as conn:
        assert conn.execute("select count(*) from cron.job where jobname = 'dalbit-cron-purge' and active").fetchone()[0] == 1  # type: ignore[index]
        jid = conn.execute("select jobid from cron.job where jobname = 'dalbit-collect'").fetchone()[0]  # type: ignore[index]
        conn.execute("delete from cron.job_run_details where jobid = %s", (jid,))
        for age in ("5 days", "4 days", "1 hour"):
            conn.execute("insert into cron.job_run_details (jobid, runid, status, start_time, end_time) values (%s, (select coalesce(max(runid), 0) + 1 from cron.job_run_details), 'succeeded', now() - %s::interval, now() - %s::interval)", (jid, age, age))
        assert conn.execute("select app.purge_cron_history()").fetchone()[0] >= 2  # type: ignore[index]
        assert conn.execute("select count(*) from cron.job_run_details where jobid = %s", (jid,)).fetchone()[0] == 1  # type: ignore[index]
        conn.rollback()


@needs_db
def test_cron_status_keeps_shape_and_reads_latest():
    with psycopg.connect(session_dsn()) as conn:
        jid = conn.execute("select jobid from cron.job where jobname = 'dalbit-collect'").fetchone()[0]  # type: ignore[index]
        conn.execute("delete from cron.job_run_details where jobid = %s", (jid,))
        conn.execute("insert into cron.job_run_details (jobid, runid, status, start_time, end_time) values (%s, (select coalesce(max(runid), 0) + 1 from cron.job_run_details), 'failed', now() - interval '10 minutes', now())", (jid,))
        conn.execute("insert into cron.job_run_details (jobid, runid, status, start_time, end_time) values (%s, (select coalesce(max(runid), 0) + 1 from cron.job_run_details), 'succeeded', now() - interval '1 minute', now())", (jid,))
        row = conn.execute("select job, last_run_at, last_status from app.cron_status() where job = 'dalbit-collect'").fetchone()
        assert row is not None and row[2] == "succeeded" and row[1] is not None
        assert conn.execute("select count(*) from app.cron_status()").fetchone()[0] >= 5  # type: ignore[index]
        conn.rollback()


# ---- A-08 / D-11 ------------------------------------------------------------------------------
@needs_db
def test_push_pending_counts_stuck_sending_rows():
    with psycopg.connect(session_dsn()) as conn:
        conn.execute("update app.notifications set push_state = 'skipped' where push_state is null or push_state = 'sending'")
        conn.execute("update app.resident_pushes set push_state = 'skipped' where push_state is null or push_state = 'sending'")
        conn.execute("update app.settings set value = '{\"enabled\": true}' where key = 'push'")
        assert conn.execute("select app.push_pending()").fetchone()[0] is False  # type: ignore[index]
        # 방금 선점한 sending 은 아직 발송 중이므로 세지 않는다
        conn.execute("insert into app.notifications (kind, target_role, push_state, pushed_at) values ('duty_gap', 'ops', 'sending', now())")
        assert conn.execute("select app.push_pending()").fetchone()[0] is False  # type: ignore[index]
        # 10분 넘게 굳은 sending 은 센다
        conn.execute("update app.notifications set pushed_at = now() - interval '11 minutes' where push_state = 'sending'")
        assert conn.execute("select app.push_pending()").fetchone()[0] is True  # type: ignore[index]
        # 30분 창을 넘으면 세지 않는다(발송 쪽이 건너뜀으로 닫는다)
        conn.execute("update app.notifications set created_at = now() - interval '40 minutes' where push_state = 'sending'")
        assert conn.execute("select app.push_pending()").fetchone()[0] is False  # type: ignore[index]
        conn.rollback()


@needs_db
@pytest.mark.asyncio
async def test_dispatch_closes_pending_when_enabled_but_keys_missing(monkeypatch):
    """스위치는 켜져 있는데 VAPID 키가 없으면 cron 이 20초마다 빈 호출을 하지 않게 30분 창의 미발송을 닫는다."""
    from app.core import appsettings

    await db.open_pool()
    async with db.tx(api_role=False) as c:
        await c.execute("update app.notifications set push_state = 'skipped' where push_state is null")
        cur = await c.execute("insert into app.notifications (kind, target_role) values ('duty_gap', 'ops') returning id")
        nid = (await cur.fetchone())["id"]
    try:
        monkeypatch.setattr(push, "keys", lambda: None)

        async def _get(key: str, default=None):
            return {"enabled": True} if key == "push" else default

        monkeypatch.setattr(appsettings, "get", _get)
        out = await push.dispatch()
        async with db.tx(api_role=False) as c:
            cur = await c.execute("select push_state from app.notifications where id = %s", (nid,))
            state = (await cur.fetchone())["push_state"]
    finally:
        async with db.tx(api_role=False) as c:
            await c.execute("update app.notifications set push_state = 'skipped', voided_at = now() where id = %s", (nid,))
        await db.close_pool()
    assert out["enabled"] is False
    assert state == "skipped"


# ---- A-07 -------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_transient_failures_do_not_delete_subscription():
    assert [push.classify(s) for s in (201, 404, 410)] == ["ok", "gone", "gone"]
    for s in (None, 429, 500, 502, 503):
        assert push.classify(s) == "transient", s
    for s in (400, 401, 403, 413):
        assert push.classify(s) == "fail", s

    class Conn:
        def __init__(self) -> None:
            self.sql: list[str] = []

        async def execute(self, sql: str, params: tuple = ()) -> None:
            self.sql.append(sql)

    c = Conn()
    stats = await push.apply_results(c, {1: "transient", 2: "transient"})
    sql = c.sql
    assert stats["transient"] == 2 and stats["fail"] == 0
    assert not any("delete" in s or "fail_count" in s for s in sql), "일시 장애는 구독을 지우거나 실패 횟수를 올리지 않는다"


# ---- D-06 / D-05 ------------------------------------------------------------------------------
@needs_db
def test_purge_ephemeral_survives_sandbox_failure():
    with psycopg.connect(session_dsn()) as conn:
        conn.execute("create or replace function app.purge_sandbox(p_hours integer default 24) returns integer language plpgsql as $$ begin raise exception 'boom'; end $$")
        conn.execute("insert into app.rate_limits (key, window_s, window_start, count) values ('zz-old', 60, now() - interval '3 days', 1)")
        out = conn.execute("select app.purge_ephemeral()").fetchone()[0]  # type: ignore[index]
        assert out["sandbox_deleted"] == -1, "체험 삭제 실패는 -1 로 표시하고 나머지 정리는 끝난다"
        assert out["rate_limits_deleted"] >= 1
        assert conn.execute("select count(*) from app.rate_limits where key = 'zz-old'").fetchone()[0] == 0  # type: ignore[index]
        conn.rollback()


@needs_db
def test_rate_limits_kept_about_25_hours():
    with psycopg.connect(session_dsn()) as conn:
        conn.execute("delete from app.rate_limits where key like 'zz-%'")
        conn.execute("insert into app.rate_limits (key, window_s, window_start, count) values ('zz-26h', 86400, now() - interval '26 hours', 1), ('zz-20h', 86400, now() - interval '20 hours', 1)")
        conn.execute("select app.purge_ephemeral()")
        keys = {r[0] for r in conn.execute("select key from app.rate_limits where key like 'zz-%'").fetchall()}
        assert keys == {"zz-20h"}
        conn.rollback()


# ---- D-09 -------------------------------------------------------------------------------------
def test_begin_api_sets_statement_timeout():
    assert "statement_timeout" in db.BEGIN_API
    assert db.BEGIN_API.startswith("begin; set local role dalbit_api")
    assert 1000 <= db.STATEMENT_TIMEOUT_MS <= 10000  # Vercel 함수 한도(10초) 안


@needs_db
@pytest.mark.asyncio
async def test_statement_timeout_cancels_slow_query(monkeypatch):
    monkeypatch.setattr(db, "BEGIN_API", "begin; set local role dalbit_api; set local statement_timeout = '300ms'")

    await db.open_pool()
    try:
        with pytest.raises(psycopg.errors.QueryCanceled):
            async with db.tx() as conn:
                await conn.execute("select pg_sleep(3)")
    finally:
        await db.close_pool()


@needs_db
@pytest.mark.asyncio
async def test_health_endpoint_cron_stale_when_http_all_401_then_ok():
    """종단: 예약 SQL 은 succeeded 인데 내부 호출 응답이 전부 401 이면 health.checks.cron 이 stale, 200 이 섞이면 ok. 응답 키 모양은 그대로."""
    with psycopg.connect(session_dsn(), autocommit=True) as c:
        jid = c.execute("select jobid from cron.job where jobname = 'dalbit-collect'").fetchone()[0]  # type: ignore[index]
        c.execute("delete from cron.job_run_details where jobid = %s", (jid,))
        c.execute("insert into cron.job_run_details (jobid, runid, status, start_time, end_time) values (%s, (select coalesce(max(runid), 0) + 1 from cron.job_run_details), 'succeeded', now() - interval '1 minute', now())", (jid,))
        c.execute("delete from net._http_response")
        for i in range(5):
            c.execute("insert into net._http_response (id, status_code) values (%s, 401)", (900001 + i,))
        try:
            ratelimit._mem.clear()
            await db.open_pool()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as cl:
                body = (await cl.get("/api/health")).json()
                assert set(body["checks"]) == {"db", "ai", "collector", "cron"}
                assert body["checks"]["cron"] == "stale" and body["status"] == "degraded"
                c.execute("insert into net._http_response (id, status_code) values (900100, 200)")
                ratelimit._mem.clear()
                assert (await cl.get("/api/health")).json()["checks"]["cron"] == "ok"
        finally:
            c.execute("delete from net._http_response where id >= 900001")
            c.execute("delete from cron.job_run_details where jobid = %s", (jid,))
            await db.close_pool()


@needs_db
@pytest.mark.asyncio
async def test_health_endpoint_cron_before_0108_keeps_old_verdict():
    """0108 적용 전 DB(app.cron_health 없음)에서도 health 가 200 이고 cron 판정이 기존대로(401 이 쌓여도 stale 로 바꾸지 않음)다.
    함수 이름을 잠시 바꿔 0108 전 상태를 흉내 내고 끝에 되돌린다."""
    with psycopg.connect(session_dsn(), autocommit=True) as c:
        jid = c.execute("select jobid from cron.job where jobname = 'dalbit-collect'").fetchone()[0]  # type: ignore[index]
        c.execute("delete from cron.job_run_details where jobid = %s", (jid,))
        c.execute("insert into cron.job_run_details (jobid, runid, status, start_time, end_time) values (%s, (select coalesce(max(runid), 0) + 1 from cron.job_run_details), 'succeeded', now() - interval '1 minute', now())", (jid,))
        c.execute("delete from net._http_response")
        for i in range(5):
            c.execute("insert into net._http_response (id, status_code) values (%s, 401)", (900201 + i,))
        c.execute("alter function app.cron_health(integer) rename to cron_health_hidden_by_test")
        try:
            ratelimit._mem.clear()
            await db.open_pool()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as cl:
                r = await cl.get("/api/health")
                body = r.json()
                assert r.status_code == 200 and body["checks"]["db"] == "ok"
                assert body["checks"]["cron"] == "ok", "0108 전에는 기존 판정(예약 SQL 성공 + 10분 안)을 그대로 쓴다"
        finally:
            c.execute("alter function app.cron_health_hidden_by_test(integer) rename to cron_health")
            c.execute("delete from net._http_response where id >= 900201")
            c.execute("delete from cron.job_run_details where jobid = %s", (jid,))
            await db.close_pool()
