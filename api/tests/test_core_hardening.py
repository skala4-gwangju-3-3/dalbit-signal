"""2차 보완 core: M1·L04·L05·L07·L16·M6 (네트워크·DB 없이). 감사 ID는 docs/보안검사.md·AUDIT_TRIAGE 참고."""
from __future__ import annotations

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

from app.core import auth, http, ratelimit
from app.routers import public_reports


# ---- M1 ---------------------------------------------------------------------------
@pytest.mark.parametrize("var", ["VERCEL", "VERCEL_ENV"])
def test_unset_app_env_on_vercel_fails_closed(monkeypatch, var):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("STATUS_TOKEN_SECRET", raising=False)
    monkeypatch.setenv(var, "1")
    with pytest.raises(RuntimeError):
        http.status_token("ABC-1234")


def test_empty_app_env_on_vercel_fails_closed(monkeypatch):
    monkeypatch.setenv("APP_ENV", "")
    monkeypatch.delenv("STATUS_TOKEN_SECRET", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(RuntimeError):
        http.status_token("ABC-1234")


def test_unset_app_env_local_still_dev(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("STATUS_TOKEN_SECRET", raising=False)
    for v in ("VERCEL", "VERCEL_ENV"):
        monkeypatch.delenv(v, raising=False)
    assert len(http.status_token("ABC-1234")) == 32


def test_secret_set_wins_on_vercel_without_app_env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("STATUS_TOKEN_SECRET", "x" * 32)
    assert len(http.status_token("ABC-1234")) == 32


# ---- L04·L05 ----------------------------------------------------------------------
class _Keys:
    """가짜 JWKS 서버: 지금 내려줄 키 집합과 받은 횟수."""

    def __init__(self):
        self.priv: dict[str, ec.EllipticCurvePrivateKey] = {}
        self.live: set[str] = set()
        self.fetches = 0

    def add(self, kid: str) -> None:
        self.priv[kid] = ec.generate_private_key(ec.SECP256R1())
        self.live.add(kid)

    def jwks(self) -> dict:
        keys = []
        for kid in self.live:
            d = ECAlgorithm(ECAlgorithm.SHA256).to_jwk(self.priv[kid].public_key(), as_dict=True)
            keys.append({**d, "kid": kid, "use": "sig", "alg": "ES256"})
        return {"keys": keys}

    def token(self, kid: str) -> str:
        now = int(time.time())
        return jwt.encode({"sub": "u-1", "aud": "authenticated", "iat": now, "exp": now + 600}, self.priv[kid], algorithm="ES256", headers={"kid": kid})


@pytest.fixture()
def jwks(monkeypatch):
    k = _Keys()
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(auth, "_jwk_client", None)

    def fetch(self):
        k.fetches += 1
        return k.jwks()

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch)
    monkeypatch.setattr(auth, "_jwk_client", auth._jwks())
    auth._bad_kids.clear()
    yield k
    auth._bad_kids.clear()
    auth._jwk_client = None


@pytest.mark.asyncio
async def test_revoked_kid_rejected_after_jwks_refresh(jwks):
    jwks.add("old")
    tok = jwks.token("old")
    assert (await auth.verify_jwt(tok))["sub"] == "u-1"
    jwks.live.discard("old")  # 폐기: JWKS 에서 빠짐
    jwks.add("new")
    auth._jwks().jwk_set_cache.put(None)  # JWK 집합 캐시(1시간)가 지나 다시 받는 순간
    assert await auth.verify_jwt(tok) is None  # 예전: PyJWKClient 의 키별 캐시(lru) 때문에 계속 통과
    assert (await auth.verify_jwt(jwks.token("new")))["sub"] == "u-1"


@pytest.mark.asyncio
async def test_unknown_kid_flood_single_jwks_fetch(jwks):
    jwks.add("good")
    assert await auth.verify_jwt(jwks.token("good")) is not None
    base = jwks.fetches
    for i in range(30):  # 매번 다른 모르는 kid
        jwks.priv[f"ghost{i}"] = ec.generate_private_key(ec.SECP256R1())
        assert await auth.verify_jwt(jwks.token(f"ghost{i}")) is None
    # 매번 다른 kid 여도 JWKS 요청은 전역 30초 간격으로 묶인다(최대 1회)
    assert jwks.fetches - base <= 1


def test_jwks_client_config_pins_cache_and_interval(jwks):
    c = auth._jwks()
    assert c.cooldown_duration == auth.JWKS_MIN_INTERVAL_S == 30
    assert c.get_signing_key.__name__ == "get_signing_key" and not hasattr(c.get_signing_key, "cache_info")  # 키별 lru 캐시 없음


# ---- L07 --------------------------------------------------------------------------
def _req(cookie: str | None):
    return SimpleNamespace(cookies={"dalbit_did": cookie} if cookie else {}, client=SimpleNamespace(host="1.2.3.4"), headers={})


def test_signed_did_roundtrip():
    c = http.sign_did("abcDEF123_-xyz")
    assert c.startswith("abcDEF123_-xyz.") and http.device_cookie(_req(c)) == "abcDEF123_-xyz"


@pytest.mark.parametrize("bad", ["rl-test-1234", "abc.0000000000000000", "abc.", ".sig", "abc.def.ghi", "a" * 200])
def test_forged_did_counts_as_no_cookie(bad):
    assert http.device_cookie(_req(bad)) is None


def test_tampered_signature_rejected():
    c = http.sign_did("device1")
    assert http.device_cookie(_req(c[:-1] + ("0" if c[-1] != "0" else "1"))) is None
    assert http.device_cookie(_req(c.replace("device1", "device2"))) is None


def test_mem_limit_ident_ignores_forged_cookie(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(ratelimit, "mem_hit", lambda key, limit, window_s: (seen.append(key) or (True, 0)))
    ratelimit.enforce_mem(_req("forged-value"), "x", 5, 60, per="device", fallback="CODE")
    ratelimit.enforce_mem(_req(http.sign_did("dev9")), "x", 5, 60, per="device", fallback="CODE")
    assert seen == ["x:f:CODE", "x:d:dev9"]


@pytest.mark.asyncio
async def test_report_limits_forged_cookie_has_no_device_keys(monkeypatch):
    async def get(key, default=None):
        return {}

    monkeypatch.setattr(ratelimit.appsettings, "get", get)
    lims, _ = await ratelimit.report_limits(_req("forged-value"))
    assert [k.split(":")[0] for k, _w, _l in lims] == ["ip"]
    lims, _ = await ratelimit.report_limits(_req(http.sign_did("dev9")))
    assert [k.split(":")[0] for k, _w, _l in lims] == ["ip", "dev", "devday"]


# ---- L16 --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "a,b",
    [
        ("Foo.Bar+x@Gmail.com", "foobar@gmail.com"),
        ("f.o.o@googlemail.com", "foo@gmail.com"),
        ("minji+news@naver.com", "minji@naver.com"),
        ("A.B@naver.com", "a.b@naver.com"),  # gmail 밖에서는 점이 다른 사서함
    ],
)
def test_mail_cap_key_normalizes_plus_and_dots(a, b):
    assert public_reports._mail_cap_addr(a) == b
