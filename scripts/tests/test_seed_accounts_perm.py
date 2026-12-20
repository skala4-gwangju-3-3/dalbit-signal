"""L26: 직원 비밀번호 파일은 처음부터 0600 으로, 이미 있는 링크·파일을 따라가지 않고 만든다."""
from __future__ import annotations

import os
import stat

from conftest import ROOT


def _mod():
    import importlib.util

    spec = importlib.util.spec_from_file_location("seed_accounts", ROOT / "scripts" / "seed_accounts.py")
    m = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(m)  # type: ignore[union-attr]
    return m


def test_file_created_0600(tmp_path):
    m = _mod()
    old = os.umask(0)  # umask 가 느슨해도 0600 이어야 한다
    try:
        p = tmp_path / "demo_accounts.env"
        m.write_secret_file(p, "A=1\n")
    finally:
        os.umask(old)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and p.read_text() == "A=1\n"
    m.write_secret_file(p, "A=2\n")  # 재실행(덮어쓰기)도 0600
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and p.read_text() == "A=2\n"


def test_symlink_target_not_followed(tmp_path):
    m = _mod()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    p = tmp_path / "demo_accounts.env"
    p.symlink_to(victim)
    m.write_secret_file(p, "A=1\n")
    assert victim.read_text() == "keep"  # 링크 대상이 덮이지 않는다
    assert not p.is_symlink() and p.read_text() == "A=1\n"


def test_inactive_profile_not_reactivated():
    m = _mod()
    assert "active = true" not in m.profile_upsert_sql(reactivate=False)
    assert "active = true" in m.profile_upsert_sql(reactivate=True)


def test_demo_accounts_env_is_gitignored():
    import subprocess

    for path in ("demo_accounts.env", "x/demo_accounts.env"):
        assert subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0
