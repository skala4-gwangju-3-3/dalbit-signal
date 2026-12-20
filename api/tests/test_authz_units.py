"""권한·개인정보·세션 보완(12/20) 단위 시험. DB·네트워크 없이 돈다.

QB-02/S-01 범위 SQL, QB-04/S-02 개인정보 안전 기본값, S-03 클라이언트 IP, S-07 세션 절대 만료·서버 폐기,
S-08 둘러보기 IP 한도, S-12 JWT 발급자·모르는 kid 부정 캐시.
"""
from __future__ import annotations

import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core import auth, http, ratelimit
from app.core.auth import Principal
from app.core.errors import ApiError
from app.domain.reports import redact, view

PII_MIN = 0.5
STORE = uuid.uuid4()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SESSION_ENC_KEY", "test-only-session-key-authz")
    monkeypatch.setenv("STATUS_TOKEN_SECRET", "test-only-status-secret")
    monkeypatch.setenv("DEVICE_HASH_SECRET", "test-only-device-secret")


def P(role: str, areas: list[str] | None = None, *, read_only: bool = False) -> Principal:
    return Principal(
        user_id=uuid.uuid4(), role=role, display_name="x", store_id=STORE if role == "merchant" else None,
        area_ids=list(areas or []), via="cookie", read_only=read_only,
    )


# ---- QB-02 / S-01: 상권 범위 -------------------------------------------------
def test_scope_sql_ops_is_everything():
    assert view.scope_sql(P("ops", ["seongsu-cafe"])) == ("", [])


@pytest.mark.parametrize("role", ["duty", "gu"])
def test_scope_sql_duty_and_gu_are_limited_to_their_areas(role):
    sql, prm = view.scope_sql(P(role, ["seongsu-cafe"]))
    assert "r.area_id = any(" in sql and prm == [["seongsu-cafe"]]


@pytest.mark.parametrize("role", ["duty", "gu"])
def test_scope_sql_empty_area_ids_sees_nothing(role):
    sql, prm = view.scope_sql(P(role, []))
    assert prm == [[]] and "any(" in sql  # 비면 전체가 아니라 아무것도 안 보인다(fail-closed)


def test_scope_sql_merchant_unchanged():
    sql, prm = view.scope_sql(P("merchant"))
    assert "store_ids" in sql and prm == [STORE]


def test_area_allowed():
    assert view.area_allowed(P("ops", []), "kondae")
    assert view.area_allowed(P("duty", ["seongsu-cafe"]), "seongsu-cafe")
    assert not view.area_allowed(P("duty", ["seongsu-cafe"]), "kondae")
    assert not view.area_allowed(P("gu", []), "kondae")
    assert not view.area_allowed(P("duty", ["seongsu-cafe"]), None)


def test_guest_duty_is_limited_to_demo_areas():
    g = auth.guest_principal(str(uuid.uuid4()), "duty")
    assert view.area_allowed(g, "kondae") and not view.area_allowed(g, "sadang")
    assert view.scope_sql(auth.guest_principal(str(uuid.uuid4()), "ops")) == ("", [])


# ---- QB-04 / S-02 / AI-1: 판정이 없으면 숨김 ----------------------------------
def row(flags, synthetic=False):
    return {"ai_flags": flags, "is_synthetic": synthetic}


@pytest.mark.parametrize("p", [P("merchant"), P("duty", ["kondae"], read_only=True), P("ops", ["kondae"], read_only=True)])
def test_text_hidden_without_pii_verdict_for_guest_and_merchant(p):
    assert view.can_see_text(p, row({}), PII_MIN) is False  # 대기(판정 없음)
    assert view.can_see_text(p, row(None), PII_MIN) is False
    assert view.can_see_text(p, row({"spam": 0.1}), PII_MIN) is False  # pii 키만 없음
    assert view.can_see_text(p, row({"pii": 0.9}), PII_MIN) is False  # 높음
    assert view.can_see_text(p, row({"pii": 0.5}), PII_MIN) is False  # 경계는 숨김
    assert view.can_see_text(p, row({"pii": 0.02}), PII_MIN) is True  # 낮다고 판정


@pytest.mark.parametrize("p", [P("merchant"), P("ops", [], read_only=True)])
def test_synthetic_text_is_visible_without_verdict(p):
    assert view.can_see_text(p, row({}, synthetic=True), PII_MIN) is True
    assert view.can_see_text(p, row({"pii": 0.9}, synthetic=True), PII_MIN) is False  # 판정이 높으면 합성도 숨김


@pytest.mark.parametrize("role", ["duty", "ops", "gu"])
def test_staff_text_rule_unchanged(role):
    for flags in ({}, {"pii": 0.9}, {"pii": 0.01}):
        assert view.can_see_text(P(role, ["kondae"]), row(flags), PII_MIN) is True


def test_summary_is_hidden_without_verdict_for_merchant_and_guest():
    r = {"ai_flags": {}, "is_synthetic": False}
    assert redact.summary_for("merchant", "윤서연 사장님 앞 소음", r, PII_MIN) == redact.HIDDEN_SUMMARY
    r2 = {"ai_flags": {"pii": 0.01}, "is_synthetic": False}
    assert redact.summary_for("merchant", "가게 앞 소음", r2, PII_MIN) == "가게 앞 소음"
    assert redact.summary_for("duty", "윤서연 사장님 앞 소음", r, PII_MIN) == "윤서연 사장님 앞 소음"


# ---- S-03: 클라이언트 IP -----------------------------------------------------
def req(headers: dict[str, str], host: str = "10.0.0.9"):
    return SimpleNamespace(headers={k.lower(): v for k, v in headers.items()}, client=SimpleNamespace(host=host))


def test_client_ip_ignores_forwarding_headers_outside_vercel(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    assert http.client_ip(req({"X-Forwarded-For": "203.0.113.7", "X-Real-IP": "203.0.113.8"})) == "10.0.0.9"


def test_client_ip_on_vercel_prefers_vercel_header(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    h = {"X-Vercel-Forwarded-For": "198.51.100.4", "X-Forwarded-For": "203.0.113.7, 198.51.100.4", "X-Real-IP": "198.51.100.4"}
    assert http.client_ip(req(h)) == "198.51.100.4"
    assert http.client_ip(req({"X-Real-IP": "198.51.100.5", "X-Forwarded-For": "1.1.1.1"})) == "198.51.100.5"
    assert http.client_ip(req({"X-Forwarded-For": "1.1.1.1"})) == "10.0.0.9"  # 믿을 헤더가 없으면 소켓 주소


def test_client_ip_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "1")
    assert http.client_ip(req({"X-Real-IP": "198.51.100.5"})) == "198.51.100.5"


# ---- S-08: 둘러보기 한도는 손님 id 가 아니라 IP 기준 --------------------------
def test_guest_requests_are_limited_per_ip_not_per_guest_id(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(auth, "GUEST_REQ_LIMIT", 5)
    ratelimit._mem.clear()
    r = SimpleNamespace(method="GET", headers={}, client=SimpleNamespace(host="192.0.2.77"), url=SimpleNamespace(path="/api/v1/reports"), state=SimpleNamespace())
    for _ in range(5):
        auth._guest_auth(r, str(uuid.uuid4()), "ops")  # 매번 새 손님 id
    with pytest.raises(ApiError) as e:
        auth._guest_auth(r, str(uuid.uuid4()), "ops")
    assert e.value.status == 429
    r2 = SimpleNamespace(**{**r.__dict__, "client": SimpleNamespace(host="192.0.2.78"), "state": SimpleNamespace()})
    assert auth._guest_auth(r2, str(uuid.uuid4()), "ops").read_only  # 다른 IP 는 영향 없음


# ---- S-07: 세션 절대 만료 + 서버 폐기 ----------------------------------------
class FakeReq:
    def __init__(self, cookie: str | None, method: str = "GET", path: str = "/api/v1/me", headers: dict[str, str] | None = None):
        self.cookies = {auth.COOKIE_NAME: cookie} if cookie else {}
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.method = method
        self.url = SimpleNamespace(path=path)
        self.state = SimpleNamespace()
        self.client = SimpleNamespace(host="127.0.0.1")


def _stub_ok(monkeypatch, sub):
    async def vj(token):
        return {"sub": sub} if token == "at-ok" else None

    async def lp(uid):
        return {"user_id": uuid.UUID(uid), "role": "duty", "store_id": None, "display_name": "d", "area_ids": ["kondae"]}

    monkeypatch.setattr(auth, "verify_jwt", vj)
    monkeypatch.setattr(auth, "load_profile", lp)


@pytest.mark.asyncio
async def test_session_older_than_absolute_limit_is_rejected(monkeypatch):
    _stub_ok(monkeypatch, str(uuid.uuid4()))
    old = auth.seal_session("at-ok", "rt", started=int(time.time()) - auth.SESSION_ABS_MAX_S - 5)
    with pytest.raises(ApiError) as e:
        await auth.authenticate(FakeReq(old))
    assert e.value.status == 401
    fresh = auth.seal_session("at-ok", "rt")
    assert (await auth.authenticate(FakeReq(fresh))).role == "duty"


@pytest.mark.asyncio
async def test_refresh_keeps_original_start_time(monkeypatch):
    sub = str(uuid.uuid4())
    _stub_ok(monkeypatch, sub)

    async def refresh(rt):
        return {"access_token": "at-ok", "refresh_token": "rt2"}

    monkeypatch.setattr(auth, "_refresh", refresh)
    started = int(time.time()) - 3600
    req_ = FakeReq(auth.seal_session("at-expired", "rt", started=started))
    await auth.authenticate(req_)
    assert auth.unseal_session(req_.state.new_session)["t0"] == started  # 갱신해도 12시간이 늘지 않는다


def test_logout_revokes_upstream_session_and_does_not_replant_cookie(monkeypatch):
    from app.main import app

    sub = str(uuid.uuid4())
    _stub_ok(monkeypatch, sub)
    called: list[str] = []

    async def upstream_logout(access_token):
        called.append(access_token)
        return True

    monkeypatch.setattr(auth, "upstream_logout", upstream_logout)
    cookie = auth.seal_session("at-ok", "rt")
    c = TestClient(app)  # with 를 쓰지 않아 lifespan(DB 풀 열기)을 건너뛴다. DB 없이 돈다.
    r = c.post("/api/v1/auth/logout", headers={"X-Requested-With": "dalbit-web", "Cookie": f"{auth.COOKIE_NAME}={cookie}"})
    assert r.status_code == 204
    assert called == ["at-ok"]
    sc = r.headers.get("set-cookie", "")
    assert f"{auth.COOKIE_NAME}=" in sc and ("max-age=0" in sc.lower() or "expires=" in sc.lower())


def test_logout_for_guest_does_not_call_upstream(monkeypatch):
    from app.main import app

    called: list[str] = []

    async def upstream_logout(access_token):
        called.append(access_token)
        return True

    monkeypatch.setattr(auth, "upstream_logout", upstream_logout)
    ratelimit._mem.clear()
    cookie = auth.seal_guest(str(uuid.uuid4()), "ops")

    async def feat(name, default=None):
        return {"guest_view": True} if name == "features" else default

    from app.core import appsettings

    monkeypatch.setattr(appsettings, "get", feat)
    c = TestClient(app)  # with 를 쓰지 않아 lifespan(DB 풀 열기)을 건너뛴다. DB 없이 돈다.
    r = c.post("/api/v1/auth/logout", headers={"X-Requested-With": "dalbit-web", "Cookie": f"{auth.COOKIE_NAME}={cookie}"})
    assert r.status_code == 204 and called == []


# ---- S-12: JWT 발급자·모르는 kid ----------------------------------------------
@pytest.fixture()
def signer(monkeypatch):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec

    private = ec.generate_private_key(ec.SECP256R1())
    calls = {"n": 0}

    def get_key(_t):
        calls["n"] += 1
        return SimpleNamespace(key=private.public_key())

    monkeypatch.setattr(auth, "_jwks", lambda: SimpleNamespace(get_signing_key_from_jwt=get_key))

    def make(**over):
        now = int(time.time())
        claims = {"sub": "u-1", "aud": "authenticated", "iat": now, "exp": now + 3600}
        claims.update(over)
        return jwt.encode(claims, private, algorithm="ES256", headers={"kid": "k1"})

    make.calls = calls
    return make


def test_issuer_mismatch_is_rejected_when_token_carries_one(signer, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    assert auth._verify_sync(signer(iss="https://abc.supabase.co/auth/v1"))["sub"] == "u-1"
    assert auth._verify_sync(signer())["sub"] == "u-1"  # iss 가 없는 로컬 가짜 Auth 토큰은 그대로
    import jwt

    with pytest.raises(jwt.InvalidIssuerError):
        auth._verify_sync(signer(iss="https://evil.example/auth/v1"))


@pytest.mark.asyncio
async def test_unknown_kid_is_negative_cached(monkeypatch):
    import jwt

    calls = {"n": 0}

    def get_key(_t):
        calls["n"] += 1
        raise jwt.PyJWKClientError("no such kid")

    monkeypatch.setattr(auth, "_jwks", lambda: SimpleNamespace(get_signing_key_from_jwt=get_key))
    auth._bad_kids.clear()
    tok = jwt.encode({"sub": "x", "aud": "authenticated", "exp": int(time.time()) + 60}, "secret", algorithm="HS256", headers={"kid": "ghost"})
    for _ in range(4):
        assert await auth.verify_jwt(tok) is None
    assert calls["n"] == 1  # 같은 모르는 kid 는 JWKS 를 다시 받으러 가지 않는다
