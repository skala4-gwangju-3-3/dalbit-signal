"""JWT 검증 시계 오차 허용 회귀 시험 (네트워크·DB 없이)."""

from __future__ import annotations

import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.core import auth


@pytest.fixture()
def signer(monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())
    fake_client = SimpleNamespace(get_signing_key_from_jwt=lambda _t: SimpleNamespace(key=private.public_key()))
    monkeypatch.setattr(auth, "_jwks", lambda: fake_client)

    def make(**over):
        now = int(time.time())
        claims = {"sub": "u-1", "aud": "authenticated", "iat": now, "exp": now + 3600}
        claims.update(over)
        return jwt.encode(claims, private, algorithm="ES256")

    return make


def test_token_from_slightly_fast_issuer_is_accepted(signer):
    # 발급 서버 시계가 우리보다 몇 초 빠르면 iat 가 '미래'다. 12/17 로컬 2초 차로 401 재현.
    tok = signer(iat=int(time.time()) + 5)
    assert auth._verify_sync(tok)["sub"] == "u-1"


def test_token_far_in_future_is_rejected(signer):
    tok = signer(iat=int(time.time()) + 600)
    with pytest.raises(jwt.ImmatureSignatureError):
        auth._verify_sync(tok)


def test_expired_beyond_leeway_is_rejected(signer):
    now = int(time.time())
    tok = signer(iat=now - 7200, exp=now - auth.JWT_LEEWAY_S - 5)
    with pytest.raises(jwt.ExpiredSignatureError):
        auth._verify_sync(tok)


def test_wrong_audience_is_rejected(signer):
    with pytest.raises(jwt.InvalidAudienceError):
        auth._verify_sync(signer(aud="anon"))
