"""M10b: 시험·QA·부하 도구는 원격(운영) DB 정보가 있으면 ALLOW_PROD_DB_TESTS=1 없이 중단한다."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import ROOT, clean_env

REMOTE = {"SUPABASE_POOLER_HOST": "aws-0-ap-northeast-2.pooler.example.invalid", "SUPABASE_DB_PASSWORD": "x", "SUPABASE_PROJECT_REF": "r"}


def test_guard_rule():
    from prod_guard import refusal

    assert refusal({}) is None  # 접속 정보 없음
    assert refusal({"DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/postgres"}) is None
    assert refusal({"DATABASE_URL": "postgresql://u:p@localhost/postgres"}) is None
    assert refusal({"DATABASE_URL": "postgresql://u:p@db.example.invalid:5432/postgres"})
    assert refusal({"DATABASE_URL": "postgresql://u:p@db.example.invalid/x", "ALLOW_PROD_DB_TESTS": "1"}) is None
    assert refusal(REMOTE)
    assert refusal({**REMOTE, "ALLOW_PROD_DB_TESTS": "1"}) is None
    assert refusal({**REMOTE, "ALLOW_PROD_DB_TESTS": "true"})  # 정확히 1 만
    # DATABASE_URL 이 로컬이면 SUPABASE_* 조각이 남아 있어도 로컬로 본다(test_db_local.sh 와 같은 판단)
    assert refusal({**REMOTE, "DATABASE_URL": "postgresql://u:p@127.0.0.1:5432/postgres"}) is None


def test_guard_cli_exit_code():
    cmd = [sys.executable, str(ROOT / "scripts" / "prod_guard.py")]
    assert subprocess.run(cmd, env=clean_env(), capture_output=True).returncode == 0
    r = subprocess.run(cmd, env=clean_env(**REMOTE), capture_output=True, text=True)
    assert r.returncode == 2 and "ALLOW_PROD_DB_TESTS" in r.stderr
    assert subprocess.run(cmd, env=clean_env(**REMOTE, ALLOW_PROD_DB_TESTS="1"), capture_output=True).returncode == 0


def _pytest_collect(extra_env: dict[str, str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    (tmp_path / ".env").write_text("", encoding="utf-8")
    env = clean_env(**extra_env, DALBIT_SECRETS=str(tmp_path / ".env"))
    return subprocess.run([sys.executable, "-m", "pytest", "-c", "pytest.ini", "--collect-only", "-q", "-p", "no:cacheprovider", "test_00_ready.py"],
                          cwd=ROOT / "qa" / "api_full", env=env, capture_output=True, text=True, timeout=120)


def test_refuses_remote_dsn_without_flag(tmp_path: Path):
    """qa/api_full: 원격 DB 정보가 있는데 플래그가 없으면 시험을 시작하지 않는다."""
    r = _pytest_collect(REMOTE, tmp_path)
    assert r.returncode != 0 and "ALLOW_PROD_DB_TESTS" in (r.stdout + r.stderr)
    ok = _pytest_collect({**REMOTE, "ALLOW_PROD_DB_TESTS": "1"}, tmp_path)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert _pytest_collect({}, tmp_path).returncode == 0  # DB 정보가 없으면(HTTP 만) 그대로 돈다


def _load_eval():
    spec = importlib.util.spec_from_file_location("qa_ai_eval", ROOT / "qa" / "ai" / "eval.py")
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_eval_db_total_never_connects_without_flag(monkeypatch: pytest.MonkeyPatch):
    import psycopg

    for k, v in REMOTE.items():
        monkeypatch.setenv(k, v)
    calls: list[object] = []
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(OSError("blocked")))
    ev = _load_eval()
    assert ev.db_total() is None and calls == []  # 접속 시도 자체가 없어야 한다
    monkeypatch.setenv("ALLOW_PROD_DB_TESTS", "1")
    assert ev.db_total() is None and len(calls) == 1  # 플래그가 있으면 시도한다(여기서는 막아 둔 가짜)


def test_run_k6_stops_before_touching_db(tmp_path: Path):
    (tmp_path / ".env").write_text("SUPABASE_POOLER_HOST=db.example.invalid\nSUPABASE_DB_PASSWORD=x\nSUPABASE_PROJECT_REF=r\n", encoding="utf-8")
    (tmp_path / "generated.env").write_text("", encoding="utf-8")
    (tmp_path / "demo_accounts.env").write_text("", encoding="utf-8")
    r = subprocess.run(["bash", str(ROOT / "loadtest" / "run_k6.sh"), "guardtest"], env=clean_env(DALBIT_SECRETS=str(tmp_path / ".env"), PATH="/usr/bin:/bin"),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "ALLOW_PROD_DB_TESTS" in r.stderr
    assert not (ROOT / "loadtest" / "results" / "2026-12-16" / "tuning" / "k6_guardtest_uvicorn.log").exists()
