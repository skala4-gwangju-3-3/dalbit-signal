"""AI 모드·환경. AI_MODE(mock 기본|recorded|live|fail|off), AI_ENV(dev 기본|eval|ci|staging|prod)."""
from __future__ import annotations

import os

from app.core import appsettings

MODES = ("mock", "recorded", "live", "fail", "off")
ENVS = ("dev", "eval", "ci", "staging", "prod")


async def get_mode() -> str:
    """환경 변수 AI_MODE가 있으면 그것, 없으면 settings 'ai'.mode, 모르는 값은 mock."""
    m = (os.environ.get("AI_MODE") or "").strip().lower()
    if not m:
        cfg = await appsettings.get("ai", {}) or {}
        m = str(cfg.get("mode", "mock")).lower()
    return m if m in MODES else "mock"


def get_env() -> str:
    e = (os.environ.get("AI_ENV") or "dev").strip().lower()
    return e if e in ENVS else "dev"
