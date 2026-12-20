"""C-09: scripts/test_db_local.sh 는 마이그레이션이 하나라도 실패하면 멈추고, 설명대로 운영 비밀·동작 값을 모두 지운다.
도커·DB 없이 확인한다: 가짜 psql 을 PATH 앞에 둔다."""
from __future__ import annotations

import subprocess
from pathlib import Path

from conftest import ROOT, clean_env

SCRIPT = ROOT / "scripts" / "test_db_local.sh"


def _sh(args: list[str], tmp: Path, extra: dict[str, str] | None = None, path_prefix: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = clean_env(NAME="fa-unit", PORT="59999", TMPDIR=str(tmp))
    if path_prefix:
        env["PATH"] = f"{path_prefix}:{env['PATH']}"
    env.update(extra or {})
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, cwd=ROOT, timeout=60)


def _fake_psql(tmp: Path) -> Path:
    """-f 로 받은 파일 안에 FAIL_ME 가 있으면 비-0, 아니면 0. 부른 파일 이름을 기록한다."""
    bindir = tmp / "bin"
    bindir.mkdir()
    p = bindir / "psql"
    p.write_text('#!/bin/bash\nwhile [ $# -gt 0 ]; do [ "$1" = "-f" ] && f="$2"; shift; done\n'
                 'echo "$f" >> "$FAKE_PSQL_LOG"\ngrep -q FAIL_ME "$f" && { echo "ERROR: boom" >&2; exit 1; }\nexit 0\n')
    p.chmod(0o755)
    return bindir


def test_apply_stops_at_first_failed_migration(tmp_path: Path):
    mig = tmp_path / "mig"
    mig.mkdir()
    (mig / "0001_ok.sql").write_text("select 1;\n")
    (mig / "0002_bad.sql").write_text("FAIL_ME;\n")
    (mig / "0003_after.sql").write_text("select 3;\n")
    log = tmp_path / "psql.log"
    p = _sh(["apply"], tmp_path, {"MIGRATIONS_DIR": str(mig), "FAKE_PSQL_LOG": str(log)}, _fake_psql(tmp_path))
    assert p.returncode != 0, p.stdout + p.stderr
    assert "FAIL 0002_bad.sql" in p.stderr
    called = [Path(x).name for x in log.read_text().split()]
    assert called == ["0001_ok.sql", "0002_bad.sql"], called  # 실패한 파일 다음은 적용하지 않는다
    assert "OK   0001_ok.sql" in p.stdout and "0003_after" not in p.stdout


def test_apply_all_ok(tmp_path: Path):
    mig = tmp_path / "mig"
    mig.mkdir()
    (mig / "0001_ok.sql").write_text("select 1;\n")
    p = _sh(["apply"], tmp_path, {"MIGRATIONS_DIR": str(mig), "FAKE_PSQL_LOG": str(tmp_path / "l")}, _fake_psql(tmp_path))
    assert p.returncode == 0 and "OK   0001_ok.sql" in p.stdout


def test_clean_removes_documented_names(tmp_path: Path):
    """설명: 운영 비밀이 들어 있을 수 있는 환경 변수를 모두 지우고 AI 는 mock. 예전 목록에는 APP_ENV·서명 비밀·VERCEL*·TRUST_PROXY_HEADERS 가 빠져 있었다."""
    leaked = {
        "APP_ENV": "prod", "STATUS_TOKEN_SECRET": "x", "DEVICE_HASH_SECRET": "x", "TEAM_DEVICE_SIGNING_SECRET": "x", "VERCEL": "1",
        "VERCEL_ENV": "production", "TRUST_PROXY_HEADERS": "1", "SESSION_ENC_KEY": "x", "INTERNAL_CRON_SECRET": "x",
        "SUPABASE_URL": "x", "OPENAI_API_KEY": "x", "DATABASE_URL": "x", "AI_MODE": "live", "MAIL_SMTP_PASSWORD": "x",
        "DALBIT_SECRETS": "/x", "WEB_PUSH_VAPID_PRIVATE_KEY": "x", "DEMO_PASSWORD_ops": "x", "ALLOW_PROD_DB_TESTS": "1",
    }
    p = _sh(["cleanenv"], tmp_path, leaked)
    assert p.returncode == 0, p.stderr
    names = {line.split("=", 1)[0] for line in p.stdout.splitlines() if "=" in line}
    assert not (names & set(leaked) - {"AI_MODE"}), names & set(leaked)
    assert "AI_MODE=mock" in p.stdout.splitlines()
    assert "PATH" in names  # 나머지 환경은 그대로


def test_api_conftest_forces_test_env_over_secret_files(tmp_path: Path):
    """문서 4절대로 .env 를 채운 뒤 pytest 를 직접 돌려도 시험 프로세스는 APP_ENV=test·AI_MODE=mock 이다(파일 값이 이기지 않는다)."""
    import sys

    (tmp_path / ".env").write_text("APP_ENV=prod\nAI_MODE=live\nAI_ENV=prod\n")
    env = clean_env()
    env["DALBIT_SECRETS"] = str(tmp_path / ".env")
    p = subprocess.run(
        [sys.executable, "-c", "import tests.conftest, os; print(os.environ['APP_ENV'], os.environ['AI_MODE'], os.environ['AI_ENV'])"],
        capture_output=True, text=True, env=env, cwd=ROOT / "api", timeout=60,
    )
    assert p.returncode == 0, p.stderr[-500:]
    assert p.stdout.split() == ["test", "mock", "ci"], p.stdout
