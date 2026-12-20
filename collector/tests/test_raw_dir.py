"""V1-09: 원자료 기본 경로가 바뀌었다. DALBIT_RAW_DIR 없이 기본 경로에 파일이 없으면 적재 도구가 어느 변수를 정하라고 알려 준다(실행 시점에, import 시점이 아니라)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

import common
import compute_residential as cr
import load_permits as lp
import load_places as lpl
import load_sdot as ls

HERE = Path(__file__).resolve().parents[1]


def test_require_raw_names_the_env_var_when_default_path_is_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("DALBIT_RAW_DIR", raising=False)
    with pytest.raises(SystemExit) as e:
        common.require_raw(tmp_path / "없는폴더")
    assert "DALBIT_RAW_DIR" in str(e.value)


def test_require_raw_passes_when_present(tmp_path, monkeypatch):
    monkeypatch.delenv("DALBIT_RAW_DIR", raising=False)
    common.require_raw(tmp_path)


def test_require_raw_when_var_is_set_but_path_missing_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("DALBIT_RAW_DIR", str(tmp_path))
    with pytest.raises(SystemExit) as e:
        common.require_raw(tmp_path / "없는폴더")
    assert str(tmp_path) in str(e.value)


@pytest.mark.parametrize(
    "call",
    [
        lambda m: m[0].list_files(),
        lambda m: m[1].weekly_files(),
        lambda m: m[1].read_xlsx_sensors(),
        lambda m: m[2].source_zip(),
        lambda m: m[3].read_living_pop({"1"}),
    ],
    ids=["permits", "sdot-weekly", "sdot-xlsx", "places", "residential"],
)
def test_loaders_fail_clearly_at_run_time(call, tmp_path, monkeypatch):
    monkeypatch.delenv("DALBIT_RAW_DIR", raising=False)
    gone = tmp_path / "없는폴더"
    monkeypatch.setattr(lp, "PERMIT_DIR", gone / "p")
    monkeypatch.setattr(ls, "SDOT_DIR", gone / "s")
    monkeypatch.setattr(ls, "XLSX", gone / "s" / "x.xlsx")
    monkeypatch.setattr(lpl, "ZIP", gone / "z.zip")
    monkeypatch.setattr(cr, "LP_DIR", gone / "l")
    with pytest.raises(SystemExit) as e:
        call((lp, ls, lpl, cr))
    assert "DALBIT_RAW_DIR" in str(e.value)


def test_import_does_not_raise_without_raw_dir(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "DALBIT_ROOT": str(tmp_path)}
    code = "import common, load_permits, load_sdot, load_places, compute_residential"
    p = subprocess.run([sys.executable, "-c", code], cwd=HERE, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_xlsx_default_path_is_read_at_call_time_not_import_time(tmp_path, monkeypatch):
    # W1-02: 기본 인자가 import 때 묶이면, 원자료가 있는 PC 에서는 바꾼 경로가 아니라 진짜 파일을 읽는다
    monkeypatch.delenv("DALBIT_RAW_DIR", raising=False)
    gone = tmp_path / "없는폴더" / "x.xlsx"
    monkeypatch.setattr(ls, "XLSX", gone)
    with pytest.raises(SystemExit) as e:
        ls.read_xlsx_sensors()
    assert str(gone) in str(e.value)
