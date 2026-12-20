"""P4: lighthouse 는 비밀을 지운 환경·고정 버전·저장소 안 전용 폴더에서 실행한다."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from conftest import ROOT


def _mod():
    spec = importlib.util.spec_from_file_location("lighthouse_tool", ROOT / "loadtest" / "lighthouse.py")
    m = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(m)  # type: ignore[union-attr]
    return m


def test_lighthouse_env_scrubbed():
    m = _mod()
    dirty = {"PATH": "/usr/bin", "HOME": "/h", "SUPABASE_DB_PASSWORD": "x", "DATABASE_URL": "u", "SUPABASE_SERVICE_ROLE_KEY": "k", "OPENAI_API_KEY": "o",
             "DALBIT_SECRETS": "/s", "INTERNAL_CRON_SECRET": "c", "SESSION_ENC_KEY": "e", "DEMO_PASSWORD_ops": "p", "VERCEL_TOKEN": "t", "MY_SECRET_THING": "s", "GITHUB_TOKEN": "g"}
    env = m.scrubbed_env(dirty)
    assert env["PATH"] == "/usr/bin" and env["CHROME_PATH"] == m.CHROME
    assert set(env) <= {"PATH", "HOME", "CHROME_PATH", "LANG", "LC_ALL", "TMPDIR", "NO_UPDATE_NOTIFIER"}
    assert not any(k for k in env if k in dirty and k not in ("PATH", "HOME"))


def test_lighthouse_version_pinned_and_cwd_in_repo():
    m = _mod()
    cmd = m.lighthouse_cmd("https://example.invalid/", Path("/o.json"))
    assert cmd[:2] == ["npx", "--yes"] and m.LH_PACKAGE in cmd
    assert "@" in m.LH_PACKAGE and m.LH_PACKAGE.split("@", 1)[1].count(".") == 2  # 12 가 아니라 12.x.y 까지 고정
    assert m.LH_CWD.resolve().is_relative_to(ROOT) and "tmp" not in str(m.LH_CWD).lower().replace(str(ROOT).lower(), "")
