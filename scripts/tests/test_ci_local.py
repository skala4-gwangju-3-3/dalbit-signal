"""C-04·D-07: 로컬 게이트 scripts/ci_local.sh 가 실제 게이트만큼 넓고, 검사가 실패하면 비-0 으로 끝난다.
실제 검사는 돌리지 않는다: --list(실행 계획만 출력)와 --only(단계 지정) 로 확인한다."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from conftest import ROOT, clean_env

SCRIPT = ROOT / "scripts" / "ci_local.sh"


def run(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=clean_env(**env), cwd=ROOT, timeout=60)


def plan(*args: str) -> str:
    p = run("--list", *args)
    assert p.returncode == 0, p.stderr
    return p.stdout


def test_plan_covers_the_gate():
    out = plan()
    for need in (
        "uv run ruff check .", "uv run mypy app", "uv run pytest -q",  # api(DB 없는 pytest)
        "../scripts/tests",  # 운영 도구 시험
        "check_contract.py",  # 계약 ↔ 구현 대조
        "validate_contract.py",  # openapi 문서 검사
        "npm run typecheck", "npm run lint", "npm test", "npm run build", "npm run analyze",  # 웹
        "gitleaks",
    ):
        assert need in out, f"게이트에 없음: {need}\n{out}"
    assert re.search(r"collector.*uv run pytest", out), "collector 시험이 없다"


def test_every_ci_yml_command_is_in_the_gate():
    """.github/workflows/ci.yml 의 run 명령(설치 제외)은 모두 로컬 게이트에 있다 → 둘이 어긋나지 않는다."""
    yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    cmds = re.findall(r"^\s*- run: (.+)$", yml, flags=re.M)
    assert cmds
    out = plan()
    missing = [c for c in cmds if c not in ("npm ci", "uv sync --locked") and c not in out]
    assert not missing, f"ci.yml 에는 있고 ci_local.sh 에는 없는 명령: {missing}"


def test_db_and_e2e_are_opt_in():
    base = plan()
    assert "test_db_local.sh" not in base and "check_migrations_fresh.sh" not in base and "npm run e2e" not in base
    assert "test_db_local.sh" in plan("--db")
    assert "check_migrations_fresh.sh" in plan("--migrations")
    assert "npm run e2e" in plan("--e2e")


def test_failing_contract_python_fails_the_gate(tmp_path: Path):
    """예전에는 `&& … || echo 건너뜀` 이라 검사가 실패해도 통과했다."""
    bad = tmp_path / "py"
    bad.write_text("#!/bin/sh\necho 계약 검사 실패 >&2\nexit 1\n")
    bad.chmod(0o755)
    p = subprocess.run(["bash", str(SCRIPT), "--only", "contract"], capture_output=True, text=True, env=clean_env(CI_CONTRACT_PY=str(bad)), cwd=ROOT, timeout=60)
    assert p.returncode != 0, p.stdout + p.stderr
    assert "건너뜀" not in p.stdout + p.stderr


def test_passing_contract_python_passes(tmp_path: Path):
    ok = tmp_path / "py"
    ok.write_text("#!/bin/sh\nexit 0\n")
    ok.chmod(0o755)
    p = subprocess.run(["bash", str(SCRIPT), "--only", "contract"], capture_output=True, text=True, env=clean_env(CI_CONTRACT_PY=str(ok)), cwd=ROOT, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr


def test_unknown_step_is_an_error():
    p = run("--only", "no-such-step")
    assert p.returncode != 0


def test_plan_runs_with_cleaned_env():
    """게이트의 모든 명령은 운영 비밀을 지운 환경에서 돈다."""
    src = SCRIPT.read_text(encoding="utf-8")
    assert "_env_clean.sh" in src and "clean_run" in src
