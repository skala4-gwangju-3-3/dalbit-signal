"""시험 공통: 비밀 파일을 환경 변수로 올리고(값은 출력하지 않는다), 시험이 만든 신고를 정리한다."""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest

SECRETS = Path(os.environ.get("DALBIT_SECRETS", "<local>/secrets"))


def _load(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


for _f in (".env", "generated.env", "demo_accounts.env"):
    _load(SECRETS / _f)
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("AI_MODE", "mock")
os.environ.setdefault("AI_ENV", "ci")

HAVE_DB = bool(os.environ.get("SUPABASE_POOLER_HOST") and os.environ.get("SUPABASE_DB_PASSWORD"))
needs_db = pytest.mark.skipif(not HAVE_DB, reason="비밀 파일(.env)이 없어 실제 Supabase 통합 시험을 건너뜀(CI 대체: 단위 시험만)")


def session_dsn() -> str:
    return (
        f"postgresql://postgres.{os.environ['SUPABASE_PROJECT_REF']}:{quote(os.environ['SUPABASE_DB_PASSWORD'], safe='')}"
        f"@{os.environ['SUPABASE_POOLER_HOST']}:5432/postgres?sslmode=require"
    )


@pytest.fixture
def created_reports() -> Iterator[list[str]]:
    """시험이 만든 신고(public_code)를 끝에 시험 표시(is_test)·보관 처리한다. 삭제하지 않는다."""
    codes: list[str] = []
    yield codes
    if codes and HAVE_DB:
        with psycopg.connect(session_dsn()) as conn:
            conn.execute(
                "update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code = any(%s))",
                (codes,),
            )
            conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))
