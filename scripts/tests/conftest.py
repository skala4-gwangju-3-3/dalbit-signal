"""운영 도구 시험 공통. 실행: cd api && env -u ... uv run pytest ../scripts/tests  (DB·네트워크·운영 비밀 없이 돈다)"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

# 운영 접속 정보는 시험이 닿지 않게 모두 지운다(이 시험들은 DB·네트워크를 쓰지 않는다)
_SECRET_PREFIX = ("SUPABASE_", "DATABASE_URL", "DALBIT_", "OPENAI_", "ANTHROPIC_", "ALLOW_PROD", "DEMO_")


def clean_env(**extra: str) -> dict[str, str]:
    e = {k: v for k, v in os.environ.items() if not k.startswith(_SECRET_PREFIX)}
    e.update(extra)
    return e


@pytest.fixture(autouse=True)
def _no_prod_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in list(os.environ):
        if k.startswith(_SECRET_PREFIX):
            monkeypatch.delenv(k, raising=False)
