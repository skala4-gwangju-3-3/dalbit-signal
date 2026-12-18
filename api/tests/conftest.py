"""시험 공통: 비밀 파일을 환경 변수로 올리고(값은 출력하지 않는다), 시험이 만든 신고를 정리한다."""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest

# 비밀 파일(.env) 경로: DALBIT_SECRETS, 없으면 저장소 루트의 .env. generated.env 등은 같은 폴더에서 찾는다.
SECRETS_ENV = Path(os.environ.get("DALBIT_SECRETS") or Path(__file__).resolve().parents[2] / ".env")
SECRETS = SECRETS_ENV.resolve().parent


def _load(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


for _f in (SECRETS_ENV, SECRETS / "generated.env", SECRETS / "demo_accounts.env"):
    _load(_f)
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("AI_MODE", "mock")
os.environ.setdefault("AI_ENV", "ci")
# 웹 푸시: 시험용 VAPID 키를 새로 만들어 쓰고(운영 키를 쓰지 않는다), 실제 푸시 서비스로는 보내지 않는다(PUSH_DRY_RUN).
from app.domain.push.webpush import generate_vapid_keys  # noqa: E402

_priv, _pub = generate_vapid_keys()
os.environ["WEB_PUSH_VAPID_PRIVATE_KEY"] = _priv
os.environ["WEB_PUSH_VAPID_PUBLIC_KEY"] = _pub
os.environ["WEB_PUSH_SUBJECT"] = "https://dalbit-signal.vercel.app/test"
os.environ["PUSH_DRY_RUN"] = "1"
os.environ["MAIL_DRY_RUN"] = "1"  # 회신 메일: 시험이 실제 주소로 보내지 않게(가짜 SMTP 시험만 이 값을 잠깐 끈다)

HAVE_DB = bool(os.environ.get("SUPABASE_POOLER_HOST") and os.environ.get("SUPABASE_DB_PASSWORD"))
needs_db = pytest.mark.skipif(not HAVE_DB, reason="비밀 파일(.env)이 없어 실제 Supabase 통합 시험을 건너뜀(CI 대체: 단위 시험만)")


def targets_prod_db() -> bool:
    """시험이 운영 DB를 가리키는가. 이 프로젝트의 원격 DB는 운영 Supabase 하나뿐이다 → localhost가 아니면 모두 운영으로 본다."""
    if not HAVE_DB and not os.environ.get("DATABASE_URL"):
        return False
    url = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_POOLER_HOST", "")
    return not any(h in url for h in ("localhost", "127.0.0.1", "[::1]"))


ALLOW_PROD_RESET = os.environ.get("ALLOW_PROD_RESET") == "1"
# 시연 초기화·시간 이동처럼 운영 시연판 전체를 바꾸는 시험. 운영 DB면 ALLOW_PROD_RESET=1 일 때만 돈다.
prod_reset = pytest.mark.skipif(
    targets_prod_db() and not ALLOW_PROD_RESET,
    reason="운영 DB에서 시연 초기화를 하지 않음(시연판 보호). 돌리려면 ALLOW_PROD_RESET=1 (qa/README_QA.md)",
)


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
