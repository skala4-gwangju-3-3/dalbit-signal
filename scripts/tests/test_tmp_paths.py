"""L25: 같은 PC 의 다른 사용자가 미리 만들어 둘 수 있는 고정 /tmp 경로를 쓰지 않는다."""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys

import pytest
from conftest import ROOT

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
