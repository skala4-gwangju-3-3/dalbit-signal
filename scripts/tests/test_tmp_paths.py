"""L25: 같은 PC 의 다른 사용자가 미리 만들어 둘 수 있는 고정 /tmp 경로를 쓰지 않는다."""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys

import pytest
from conftest import ROOT, clean_env

SHELLS = sorted((ROOT / "scripts").glob("*.sh"))
DEPLOY = ["deploy_backend.sh", "deploy_full.sh", "deploy_staged.sh", "check_migrations_fresh.sh"]


@pytest.mark.parametrize("sh", SHELLS, ids=lambda p: p.name)
def test_shell_syntax(sh):
    assert subprocess.run(["bash", "-n", str(sh)], capture_output=True).returncode == 0


@pytest.mark.parametrize("name", DEPLOY)
def test_no_fixed_tmp_in_scripts(name):
    text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    assert not re.search(r"/tmp/|:-/tmp", code), "고정 /tmp 경로 대신 mktemp -d 를 쓴다"
    assert "mktemp" in code


def test_no_fixed_tmp_in_python():
    for rel in ("collector/load_permits.py", "collector/write_report.py", "tools/schema_dryrun.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "gettempdir()" not in text, rel
        assert not re.search(r'["\']/tmp', text), rel


def test_private_tmp_dir_is_0700_and_checks_owner(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "collector"))
    import common

    monkeypatch.setattr(common.tempfile, "gettempdir", lambda: str(tmp_path))
    d = common.private_tmp_dir()
    assert d.parent == tmp_path and stat.S_IMODE(d.stat().st_mode) == 0o700 and d.stat().st_uid == os.getuid()
    assert common.private_tmp_dir() == d  # 다시 불러도 같은 폴더
    # 다른 사람이 같은 이름으로 미리 만들어 둔 폴더(권한이 열려 있음)는 쓰지 않고 중단한다
    d.chmod(0o755)
    with pytest.raises(RuntimeError):
        common.private_tmp_dir()
    d.chmod(0o700)
    # 심볼릭 링크로 바꿔 치기해도 중단한다
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    d.rmdir()
    d.symlink_to(other)
    with pytest.raises(RuntimeError):
        common.private_tmp_dir()


# ---- test_db_local.sh 의 상태 폴더(.env·auth.pid)를 예측 가능한 고정 경로로 쓰지 않는다 ----
DB_LOCAL = ROOT / "scripts" / "test_db_local.sh"


def _statedir(tmp_path, name="g-x", **extra):
    env = {**clean_env(TMPDIR=str(tmp_path), NAME=name), **extra}
    return subprocess.run(["bash", str(DB_LOCAL), "statedir"], capture_output=True, text=True, env=env)


def test_db_local_state_is_private_per_user(tmp_path):
    r = _statedir(tmp_path)
    assert r.returncode == 0, r.stderr
    d = pathlib.Path(r.stdout.strip())
    assert d.parent.parent == tmp_path and d.name == "g-x" and d.parent.name != "dalbit-test-g-x"
    for p in (d, d.parent):
        st = p.stat()
        assert stat.S_IMODE(st.st_mode) == 0o700 and st.st_uid == os.getuid()
    assert _statedir(tmp_path).stdout.strip() == str(d)  # 다시 불러도 같은 폴더(up→test→down 이 같은 곳을 쓴다)


def test_db_local_state_rejects_symlink_and_loose_perms(tmp_path):
    d = pathlib.Path(_statedir(tmp_path).stdout.strip())
    base = d.parent
    base.chmod(0o755)  # 다른 사람이 열어 둔 폴더와 같은 모양
    assert _statedir(tmp_path).returncode != 0
    base.chmod(0o700)
    d.chmod(0o777)
    assert _statedir(tmp_path).returncode != 0
    d.chmod(0o700)
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    d.rmdir()
    d.symlink_to(other)  # 심볼릭 링크로 바꿔 치기(.env 덮어쓰기·auth.pid kill 의 통로)
    assert _statedir(tmp_path).returncode != 0
    d.unlink()
    shutil.rmtree(base)
    base.symlink_to(other)
    assert _statedir(tmp_path).returncode != 0
    assert not list(other.iterdir())  # 링크 너머에 아무것도 만들지 않았다


@pytest.mark.parametrize("name", ["../x", "a/b", "..", "-x", "a b"])
def test_db_local_rejects_unsafe_name(tmp_path, name):
    assert _statedir(tmp_path, name=name).returncode != 0
