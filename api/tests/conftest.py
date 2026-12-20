"""시험 공통: 비밀 파일을 환경 변수로 올리고(값은 출력하지 않는다), 시험이 만든 신고를 정리한다."""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote, urlsplit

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
if os.environ.get("ALLOW_PROD_DB_TESTS") == "1":  # 운영 DB 시험(qa/README_QA.md)은 파일·셸 값을 그대로 쓰되 기본만 채운다
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault("AI_MODE", "mock")
    os.environ.setdefault("AI_ENV", "ci")
else:  # 그 밖에는 비밀 파일(.env)에 운영 값(APP_ENV=prod·AI_MODE=live)이 있어도 시험은 항상 시험·mock 으로 돈다(setdefault 는 파일 값이 이긴다)
    os.environ["APP_ENV"] = "test"
    os.environ["AI_MODE"] = "mock"
    os.environ["AI_ENV"] = "ci"
# 웹 푸시: 시험용 VAPID 키를 새로 만들어 쓰고(운영 키를 쓰지 않는다), 실제 푸시 서비스로는 보내지 않는다(PUSH_DRY_RUN).
from app.domain.push.webpush import generate_vapid_keys  # noqa: E402

_priv, _pub = generate_vapid_keys()
os.environ["WEB_PUSH_VAPID_PRIVATE_KEY"] = _priv
os.environ["WEB_PUSH_VAPID_PUBLIC_KEY"] = _pub
os.environ["WEB_PUSH_SUBJECT"] = "https://dalbit-signal.vercel.app/test"
os.environ["PUSH_DRY_RUN"] = "1"
os.environ["MAIL_DRY_RUN"] = "1"  # 회신 메일: 시험이 실제 주소로 보내지 않게(가짜 SMTP 시험만 이 값을 잠깐 끈다)

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _host(url: str) -> str:
    """접속 주소(URL 또는 호스트 이름)에서 호스트만."""
    return (urlsplit(url if "://" in url else f"//{url}").hostname or "").lower()


def _is_local(url: str) -> bool:
    return _host(url) in LOCAL_HOSTS


def local_dsn() -> str | None:
    """명시적인 로컬 DB 주소. DATABASE_URL 이 localhost/127.0.0.1 일 때만(scripts/test_db_local.sh 가 이것을 정해 준다)."""
    url = os.environ.get("DATABASE_URL", "")
    return url if url and _is_local(url) else None


def _remote_env() -> bool:
    """셸에 원격(운영 Supabase) 접속 정보가 있는가 — DATABASE_URL 이 원격이거나, SUPABASE_* 조각이 있다."""
    url = os.environ.get("DATABASE_URL", "")
    if url:
        return not _is_local(url)
    return bool(os.environ.get("SUPABASE_POOLER_HOST") and os.environ.get("SUPABASE_DB_PASSWORD") and not _is_local(os.environ["SUPABASE_POOLER_HOST"]))


# 운영 DB 시험은 이 플래그가 있을 때만(셸에 SUPABASE_* 가 남아 있어도 기본은 건너뛴다). qa/README_QA.md
ALLOW_PROD_DB_TESTS = os.environ.get("ALLOW_PROD_DB_TESTS") == "1"
HAVE_DB = bool(local_dsn()) or (ALLOW_PROD_DB_TESTS and bool(os.environ.get("SUPABASE_POOLER_HOST") and os.environ.get("SUPABASE_DB_PASSWORD")))
if local_dsn():
    os.environ.setdefault("YJ_LOCAL_DB", local_dsn())  # type: ignore[arg-type]  # 야장·초기화 시험(로컬 전용)이 같은 DB 를 쓴다
# 안전 장치: 운영 접속 정보가 환경에 있어도 시험이 운영으로 새지 않게 한다.
#  - 로컬 DB(DATABASE_URL=127.0.0.1…) 시험인데 Supabase Auth 주소가 로컬이 아니면 Auth 접속 정보를 지운다(운영 Auth 로 로그인 시도 방지).
#  - 로컬 주소도 없고 ALLOW_PROD_DB_TESTS=1 도 없으면 DB 접속 정보를 지운다(앱이 우연히 운영 DB 에 붙는 것 방지).
_AUTH = ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_ANON_KEY", "SUPABASE_PUBLISHABLE_KEY")
_DBENV = ("DATABASE_URL", "SUPABASE_DB_PASSWORD", "SUPABASE_POOLER_HOST", "SUPABASE_PROJECT_REF")
if local_dsn():
    if not _is_local(os.environ.get("SUPABASE_URL", "http://127.0.0.1")):
        for _n in _AUTH:
            os.environ.pop(_n, None)
elif not ALLOW_PROD_DB_TESTS:
    for _n in _DBENV:
        os.environ.pop(_n, None)
needs_db = pytest.mark.skipif(
    not HAVE_DB,
    reason=(
        "로컬 DB 주소(DATABASE_URL=postgresql://…@127.0.0.1:…)가 없어 DB 통합 시험을 건너뜀 — scripts/test_db_local.sh 참고. "
        "운영 DB 로 돌리려면 ALLOW_PROD_DB_TESTS=1 (qa/README_QA.md)"
    ),
)
# 데이터(날씨·유동인구·상권 실경계)가 있어야 하는 시험: 새 로컬 DB 에는 없다. 로컬이면 이유를 밝히고 건너뛴다. 운영 DB·적재한 DB 는 DALBIT_HAS_DATA=1 로 켠다.
HAS_DATA = os.environ.get("DALBIT_HAS_DATA") == "1" or (HAVE_DB and not local_dsn())
needs_data = pytest.mark.skipif(
    not HAS_DATA,
    reason="수집 데이터(날씨·유동인구)·상권 실경계가 필요한 시험 — 새 로컬 DB 에는 없어 건너뜀(적재했다면 DALBIT_HAS_DATA=1)",
)


def targets_prod_db() -> bool:
    """시험이 운영 DB를 가리키는가. 이 프로젝트의 원격 DB는 운영 Supabase 하나뿐이다 → localhost가 아니면 모두 운영으로 본다."""
    if not HAVE_DB and not os.environ.get("DATABASE_URL"):
        return False
    url = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_POOLER_HOST", "")
    return not _is_local(url)


ALLOW_PROD_RESET = os.environ.get("ALLOW_PROD_RESET") == "1"
# 시연 초기화·시간 이동처럼 운영 시연판 전체를 바꾸는 시험. 운영 DB면 ALLOW_PROD_RESET=1 일 때만 돈다.
prod_reset = pytest.mark.skipif(
    targets_prod_db() and not ALLOW_PROD_RESET,
    reason="운영 DB에서 시연 초기화를 하지 않음(시연판 보호). 돌리려면 ALLOW_PROD_RESET=1 (qa/README_QA.md)",
)


def session_dsn(port: int = 5432) -> str:
    """DB 시험이 직접 여는 연결 주소. 로컬이면 DATABASE_URL 그대로, 운영(ALLOW_PROD_DB_TESTS=1)이면 Supabase 풀러."""
    if (url := local_dsn()) is not None:
        return url
    if not ALLOW_PROD_DB_TESTS:
        raise RuntimeError("운영 DB 접속은 ALLOW_PROD_DB_TESTS=1 일 때만 — 로컬 DB 는 DATABASE_URL 로 지정(scripts/test_db_local.sh)")
    return (
        f"postgresql://postgres.{os.environ['SUPABASE_PROJECT_REF']}:{quote(os.environ['SUPABASE_DB_PASSWORD'], safe='')}"
        f"@{os.environ['SUPABASE_POOLER_HOST']}:{port}/postgres?sslmode=require"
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


# 시험은 모두 같은 IP(testclient)로 접수한다 → 접수·메일·새 기기의 IP 카운터(app.rate_limits)가 시험과 실행 사이에 쌓인다.
# 같은 DB 에서 10분 안에 다시 돌리면(또는 앞 시험이 많이 접수했으면) 접수가 429 로 막혀 메일·접수 시험이 실패했다.
# 로컬 DB 시험은 매 시험 앞에 이 카운터만 지운다(기기 키 dev:·devday: 는 기기마다 달라 쌓이지 않으므로 두지 않는다).
# 하루 발송 상한(DAILY_SEND_CAP)은 mail_outbox 행 수로 센다 → 메일 시험의 conn 픽스처가 따로 상한을 올린다(test_reply_mail.py).
_SHARED_COUNTER_KEYS = ("ip:%", "newdev%", "mail%")  # newdev% 는 newdevc:(쿠키 발급 한도)도 포함한다
_counter_conn: psycopg.Connection | None = None


def reset_shared_counters() -> None:
    """로컬 DB 일 때만. 운영 DB 시험(ALLOW_PROD_DB_TESTS=1)에서는 아무것도 지우지 않는다."""
    global _counter_conn
    url = local_dsn()
    if url is None:
        return
    if _counter_conn is None or _counter_conn.closed:
        _counter_conn = psycopg.connect(url, autocommit=True)
    try:
        _counter_conn.execute("delete from app.rate_limits where key like any(%s)", (list(_SHARED_COUNTER_KEYS),))
    except psycopg.errors.UndefinedTable:
        pass  # 마이그레이션 전(DB 가 비어 있음)


@pytest.fixture(autouse=True)
def _isolate_shared_counters() -> None:
    reset_shared_counters()
