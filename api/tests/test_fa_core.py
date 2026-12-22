"""12/20 정밀 분석 core 갈래: A-12(입력 500) · A-16(시연 초기화 키) · A-17(로그인 상위 오류) · A-18(재전송과 한도) · D-04(원문 해시).

앞쪽 단위 시험은 DB 없이 돈다. 'needs_db' 시험은 로컬 DB(scripts/test_db_local.sh)에서만 돈다.
"""
from __future__ import annotations

import asyncio
import hashlib
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

from app.core import auth
from app.core.errors import ApiError
from app.core.http import device_cookie, sign_did, team_cookie_ok
from app.routers import auth_me, demo, metrics
from tests.conftest import needs_db, session_dsn

# ---------------------------------------------------------------- A-12


def test_device_cookie_non_ascii_signature_is_ignored_not_500():
    # 서명 자리에 비ASCII: hmac.compare_digest(str, str) 은 TypeError → 500 이었다
    req = SimpleNamespace(cookies={"dalbit_did": "abc123.é한글서명"})
    assert device_cookie(req) is None  # type: ignore[arg-type]
    good = SimpleNamespace(cookies={"dalbit_did": sign_did("abc123")})
    assert device_cookie(good) == "abc123"  # type: ignore[arg-type]


def test_team_cookie_superscript_digit_is_false_not_500():
    assert team_cookie_ok("²³.deadbeef") is False  # '²'.isdigit() 은 True 지만 int('²') 는 ValueError
    assert team_cookie_ok("９９９９９９９９９９.x") is False  # 전각 숫자도 같은 길


def test_csrf_header_non_ascii_is_403_not_500():
    assert auth.csrf_ok("dalbit-web") is True
    assert auth.csrf_ok("é") is False
    assert auth.csrf_ok("") is False
    req = SimpleNamespace(headers={"x-requested-with": "é"}, method="POST", client=SimpleNamespace(host="203.0.113.7"), url=SimpleNamespace(path="/api/v1/x"), state=SimpleNamespace())
    with pytest.raises(ApiError) as e:
        auth._guest_auth(req, str(uuid.uuid4()))  # type: ignore[arg-type]
    assert e.value.status == 403


@pytest.mark.asyncio
async def test_metrics_naive_from_is_422_not_500():
    p = SimpleNamespace(read_only=False, area_ids=[])
    with pytest.raises(ApiError) as e:
        await metrics.get_metrics_summary(SimpleNamespace(), from_=datetime(2026, 12, 1), to=None, p=p)  # type: ignore[arg-type]
    assert e.value.status == 422
    with pytest.raises(ApiError) as e2:
        await metrics.get_metrics_summary(SimpleNamespace(), from_=None, to=datetime(2026, 12, 1), p=p)  # type: ignore[arg-type]
    assert e2.value.status == 422


# ---------------------------------------------------------------- A-16


def test_reset_prefixes_cover_new_device_keys():
    assert {"ip:", "dev:", "devday:", "sbx:", "newdev:", "newdevc:"} <= set(demo.RESET_RL_PREFIXES)
    assert not any("login:".startswith(p) or p.startswith("login") for p in demo.RESET_RL_PREFIXES)


@needs_db
@pytest.mark.asyncio
async def test_reset_clears_newdev_keys_and_keeps_login(monkeypatch):
    from tests.test_demo_reset_local import _seed_duty
    from tests.test_yajang_synthetic import _clean, _client, _q

    await _clean()
    await _seed_duty()
    try:
        await _q("delete from app.rate_limits")
        await _q(
            "insert into app.rate_limits (key, window_start, window_s, count) values "
            "('newdev:abc', now(), 600, 9), ('newdevc:abc', now(), 600, 9), ('ip:abc', now(), 600, 9), ('login:ip:abc', now(), 600, 4), ('mail:abc', now(), 86400, 5)"
        )
        async with _client(monkeypatch, "1") as c:
            r = await c.post("/api/v1/demo/reset")
            assert r.status_code == 200, r.text
            assert r.json()["rate_limits_cleared"] == 3
        left = {r["key"] for r in await _q("select key from app.rate_limits")}
        assert left == {"login:ip:abc", "mail:abc"}, left
    finally:
        await _clean()
        await _q("delete from app.duty_roster")
        await _q("delete from app.rate_limits")


# ---------------------------------------------------------------- A-17


class _Cur:
    def __init__(self, row: dict[str, Any] | None = None) -> None:
        self.row = row

    async def fetchone(self) -> dict[str, Any] | None:
        return self.row


class _Db:
    def __init__(self) -> None:
        self.hits = 0
        self.refunds = 0
        self.refund_keys: list[list[str]] = []
        self.count: dict[str, int] = {}

    @asynccontextmanager
    async def tx(self):  # type: ignore[no-untyped-def]
        db = self

        class Conn:
            async def execute(self, sql: str, params: Any = ()) -> _Cur:
                if "rl_hit" in sql:
                    db.hits += 1
                    k, _w, lim = params
                    db.count[k] = db.count.get(k, 0) + 1
                    return _Cur({"allowed": db.count[k] <= lim, "retry_after_s": 30})
                if "update app.rate_limits" in sql:
                    db.refunds += 1
                    db.refund_keys.append(list(params[0]))
                    for k in params[0]:
                        db.count[k] = max(db.count.get(k, 0) - 1, 0)
                    return _Cur()
                raise AssertionError(sql)

        yield Conn()


def _login_with_upstream(monkeypatch: pytest.MonkeyPatch, status: int, fake: _Db | None = None) -> tuple[_Db, ApiError]:
    fake = fake or _Db()

    class Resp:
        status_code = status

        def json(self) -> dict[str, Any]:
            return {}

    class Client:
        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def post(self, *a: Any, **k: Any) -> Resp:
            return Resp()

    monkeypatch.setattr(auth_me.db, "tx", fake.tx)
    monkeypatch.setattr(auth_me.httpx, "AsyncClient", lambda **k: Client())
    monkeypatch.setenv("SUPABASE_URL", "http://x.invalid")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "k")
    monkeypatch.setattr(auth_me, "client_ip", lambda r: "203.0.113.9")
    req = SimpleNamespace(headers={}, client=SimpleNamespace(host="203.0.113.9"), url=SimpleNamespace(scheme="https"))
    body = auth_me.LoginRequest(email="staff@example.com", password="whatever-pass-1")
    with pytest.raises(ApiError) as e:
        asyncio.run(auth_me.login(body, req))  # type: ignore[arg-type]
    return fake, e.value


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_upstream_5xx_429_is_refunded_and_503(monkeypatch, status):
    fake, err = _login_with_upstream(monkeypatch, status)
    assert err.status == 503, err.status
    assert fake.refunds == 1  # 계정(이메일) 잠금 횟수에는 세지 않는다
    assert [k.split(":")[:2] for k in fake.refund_keys[0]] == [["login", "em"]], fake.refund_keys  # IP 키는 돌려주지 않는다(R1R-08)


def test_upstream_5xx_ip_limit_still_applies_so_logins_do_not_pass_through_forever(monkeypatch):
    """상위가 계속 500 이어도 같은 IP 의 시도는 IP 한도(10분 50회)에 걸린다. 환불이 IP 키까지 하면 60번이어도 계속 상위로 넘어갔다."""
    fake = _Db()
    errs = [_login_with_upstream(monkeypatch, 500, fake)[1] for _ in range(60)]
    assert [e.status for e in errs[:50]] == [503] * 50
    assert [e.status for e in errs[50:]] == [429] * 10
    em = next(k for k in fake.count if k.startswith("login:em:"))
    assert fake.count[em] == 0  # 환불된 503 50번도, IP 한도로 막힌 429 10번도 계정 잠금에 안 남는다(A-17, V1-02)
    # 상위가 살아난 뒤 같은 계정으로 틀린 비밀번호 5번이면 여전히 잠긴다는 것은 아래 시험이 따로 본다.


def test_account_not_locked_after_ip_limit_blocked_attempts(monkeypatch):
    fake = _Db()
    for _ in range(60):
        _login_with_upstream(monkeypatch, 500, fake)
    ip = next(k for k in fake.count if k.startswith("login:ip:"))
    fake.count[ip] = 0  # IP 창이 지난 뒤
    errs = [_login_with_upstream(monkeypatch, 401, fake)[1] for _ in range(auth_me.LOGIN_LIMIT)]
    assert [e.status for e in errs] == [401] * auth_me.LOGIN_LIMIT  # 틀린 비밀번호가 없었던 계정이 잠겨 있지 않다
    assert _login_with_upstream(monkeypatch, 401, fake)[1].status == 429  # 틀린 비밀번호 5번이면 여전히 잠긴다


@pytest.mark.parametrize("status", [400, 401, 422])
def test_upstream_auth_failure_still_counts_and_401(monkeypatch, status):
    fake, err = _login_with_upstream(monkeypatch, status)
    assert err.status == 401
    assert fake.refunds == 0  # 비밀번호 틀림은 그대로 센다


# ---------------------------------------------------------------- D-04 (단위)


def test_idem_hash_is_keyed_and_not_plain_sha256(monkeypatch):
    from app.routers.public_reports import idem_hash

    masked = "손님이 [전화번호] 로 전화해 달래요"
    h = idem_hash("qrtoken12345", "ko", masked)
    assert isinstance(h, bytes) and len(h) == 32
    plain = hashlib.sha256(f"qrtoken12345|ko|{masked}".encode()).digest()
    assert h != plain  # 소금 없는 SHA-256 이면 안 된다
    assert idem_hash("qrtoken12345", "ko", masked) == h  # 같은 입력은 같은 값(재전송 판별)
    assert idem_hash("qrtoken12345", "en", masked) != h
    monkeypatch.setenv("DEVICE_HASH_SECRET", "another-server-secret")
    assert idem_hash("qrtoken12345", "ko", masked) != h  # 서버 비밀이 달라지면 달라진다


# ---------------------------------------------------------------- DB 시험


def _qr(zone: str) -> str:
    with psycopg.connect(session_dsn()) as conn:
        return conn.execute("select qr_token from app.zones where id = %s", (zone,)).fetchone()[0]  # type: ignore[index]


def _post(client, qr: str, text: str, key: str):
    return client.post("/api/v1/public/reports", json={"qr_token": qr, "text": text, "lang": "ko"}, headers={"Idempotency-Key": key})


@pytest.fixture
def web():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def _cleanup_keys(codes: list[str]) -> None:
    with psycopg.connect(session_dsn(), autocommit=True) as conn:
        conn.execute("delete from app.rate_limits where key like 'zz-fa:%' or key like 'newdev:%'")
        if codes:
            conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))


@needs_db
def test_replay_returns_200_even_when_limited(web, monkeypatch):
    """한도가 1이라 새 접수는 429, 이미 저장된 접수의 같은 키·같은 본문 재전송은 한도를 쓰지 않고 200."""
    from app.routers import public_reports

    async def lim(request, did=None):
        return [("zz-fa:lim", 600, 1)], "normal"

    monkeypatch.setattr(public_reports, "report_limits", lim)
    qr = _qr("SS-2")
    k1, k2 = str(uuid.uuid4()), str(uuid.uuid4())
    codes: list[str] = []
    try:
        _cleanup_keys([])
        r1 = _post(web, qr, "[QA시험] 재전송 한도 시험 가", k1)
        assert r1.status_code == 201, r1.text
        codes.append(r1.json()["public_code"])
        r2 = _post(web, qr, "[QA시험] 재전송 한도 시험 나", k2)
        assert r2.status_code == 429, r2.text  # 새 접수의 한도는 그대로
        rep = _post(web, qr, "[QA시험] 재전송 한도 시험 가", k1)
        assert rep.status_code == 200, rep.text  # 재전송은 한도 앞에서 막히지 않는다
        assert rep.json()["public_code"] == codes[0]
        bad = _post(web, qr, "[QA시험] 다른 본문", k1)
        assert bad.status_code == 429, bad.text  # 본문이 다르면 재전송이 아니므로 한도가 먼저
        with psycopg.connect(session_dsn()) as conn:
            n = conn.execute("select count from app.rate_limits where key = 'zz-fa:lim'").fetchone()[0]  # type: ignore[index]
        assert n == 3  # 재전송(200)은 한도를 쓰지 않았다: 접수 1 + 새 접수 429 + 다른 본문 429
    finally:
        _cleanup_keys(codes)


@needs_db
def test_idem_hash_stored_is_keyed_and_replay_200(web):
    from app.routers.public_reports import idem_hash

    qr = _qr("SS-2")
    key = str(uuid.uuid4())
    text = "[QA시험] 사장님 전화 010-1234-5678 로 연락 주세요"
    codes: list[str] = []
    try:
        _cleanup_keys([])
        r = _post(web, qr, text, key)
        assert r.status_code == 201, r.text
        codes.append(r.json()["public_code"])
        with psycopg.connect(session_dsn()) as conn:
            masked, bh = conn.execute("select text_masked, idem_body_hash from app.reports where idempotency_key = %s", (key,)).fetchone()  # type: ignore[misc]
        assert "010-1234-5678" not in masked
        raw_sha = hashlib.sha256(f"{qr}|ko|{text}".encode()).digest()
        masked_sha = hashlib.sha256(f"{qr}|ko|{masked}".encode()).digest()
        assert bytes(bh) not in (raw_sha, masked_sha)  # 번호를 대입해 맞춰 볼 수 있는 해시가 아니다
        assert bytes(bh) == idem_hash(qr, "ko", masked)
        again = _post(web, qr, text, key)
        assert again.status_code == 200 and again.json()["public_code"] == codes[0]
        assert _post(web, qr, text + "다름", key).status_code == 409
    finally:
        _cleanup_keys(codes)


@needs_db
def test_purge_clears_idem_after_24h():
    ins = (
        "insert into app.reports (public_code, zone_id, area_id, lang, text_masked, category, urgency, rule_category, rule_urgency, ai_source, status, store_ids, "
        " ack_due_at, action_due_at, reply_due_at, is_test, idempotency_key, idem_body_hash, created_at) "
        "select %(code)s, z.id, z.area_id, 'ko', '정리 시험', 'noise'::app.category, 'normal'::app.urgency, 'noise'::app.category, 'normal'::app.urgency, 'rule', 'assigned', '{}'::uuid[], "
        " now() + interval '1 hour', now() + interval '2 hours', now() + interval '3 hours', true, %(k)s, %(h)s, now() - make_interval(hours => %(age)s) "
        "from app.zones z where z.id = 'SS-2'"
    )
    with psycopg.connect(session_dsn()) as conn:
        old_k, new_k = uuid.uuid4(), uuid.uuid4()
        conn.execute(ins, {"code": "SS2-ZF01", "k": old_k, "h": b"o" * 32, "age": 25})
        conn.execute(ins, {"code": "SS2-ZF02", "k": new_k, "h": b"n" * 32, "age": 2})
        out = conn.execute("select app.purge_ephemeral()").fetchone()[0]  # type: ignore[index]
        assert out["idem_cleared"] >= 1
        old = conn.execute("select idempotency_key, idem_body_hash from app.reports where public_code = 'SS2-ZF01'").fetchone()
        new = conn.execute("select idempotency_key, idem_body_hash from app.reports where public_code = 'SS2-ZF02'").fetchone()
        assert old == (None, None)
        assert new is not None and new[0] == new_k and bytes(new[1]) == b"n" * 32  # 24시간 안 재전송 판별은 그대로
        conn.rollback()

