"""HMAC 비밀이 비어 있으면 prod·preview에서는 공개 상수로 대신하지 않고 막는다(보안 감사 F-572310aebd)."""
from __future__ import annotations

import pytest

from app.core import http


@pytest.mark.parametrize("env", ["prod", "preview", "production", ""])
def test_missing_secret_fails_closed_outside_dev(monkeypatch, env):
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.delenv("STATUS_TOKEN_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        http.status_token("ABC-1234")


@pytest.mark.parametrize("env", ["local", "test", "ci", "loadtest"])
def test_dev_fallback_kept_for_local_and_tests(monkeypatch, env):
    monkeypatch.setenv("APP_ENV", env)
    monkeypatch.delenv("STATUS_TOKEN_SECRET", raising=False)
    assert len(http.status_token("ABC-1234")) == 32


def test_set_secret_wins_in_prod(monkeypatch):
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("STATUS_TOKEN_SECRET", "x" * 32)
    a = http.status_token("ABC-1234")
    monkeypatch.setenv("STATUS_TOKEN_SECRET", "y" * 32)
    assert http.status_token("ABC-1234") != a
