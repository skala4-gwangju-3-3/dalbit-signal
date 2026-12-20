"""R3R-10: 배포 가드가 넘기는 커밋 표식(DALBIT_COMMIT_SHA)이 헬스 version 에 닿는다. DB 불필요."""
from __future__ import annotations

import pytest

from app.core import config


def test_dalbit_commit_sha_wins(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DALBIT_COMMIT_SHA", "abcdef0123456789abcdef")
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "ffffffffffff")
    assert config.version() == "abcdef012345"


def test_falls_back_to_vercel_sha_then_deployment_then_dev(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DALBIT_COMMIT_SHA", raising=False)
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "1234567890abcdef")
    assert config.version() == "1234567890ab"
    monkeypatch.delenv("VERCEL_GIT_COMMIT_SHA")
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "dpl_xyz")
    assert config.version() == "dpl_xyz"
    monkeypatch.delenv("VERCEL_DEPLOYMENT_ID")
    assert config.version() == "dev"


def test_dirty_suffix_is_kept_after_the_12_chars(monkeypatch: pytest.MonkeyPatch):
    """V1-04: 변경이 섞인 배포(가드가 -dirty 를 붙인다)는 헬스 version 에서 깨끗한 배포와 구분된다."""
    monkeypatch.setenv("DALBIT_COMMIT_SHA", "abcdef0123456789abcdef-dirty")
    assert config.version() == "abcdef012345-dirty"
    monkeypatch.setenv("DALBIT_COMMIT_SHA", "abcdef0123456789abcdef")
    assert config.version() == "abcdef012345"  # 깨끗한 배포는 12자리 그대로
