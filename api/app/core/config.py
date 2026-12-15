"""환경 변수 읽기. 값은 로그·응답에 내지 않는다."""
import os
from urllib.parse import quote


def database_url() -> str:
    """풀러 6543(트랜잭션 모드). DATABASE_URL이 없으면 SUPABASE_* 로 조립한다(SPEC 0-2)."""
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    host = os.environ["SUPABASE_POOLER_HOST"]
    ref = os.environ["SUPABASE_PROJECT_REF"]
    pw = quote(os.environ["SUPABASE_DB_PASSWORD"], safe="")
    return f"postgresql://postgres.{ref}:{pw}@{host}:6543/postgres?sslmode=require"


def app_env() -> str:
    return os.environ.get("APP_ENV", "local")


def region() -> str:
    return os.environ.get("VERCEL_REGION", "local")


def version() -> str:
    return (os.environ.get("VERCEL_GIT_COMMIT_SHA") or os.environ.get("VERCEL_DEPLOYMENT_ID") or "dev")[:12]


def data_mode(setting: str | None = None) -> str:
    """live | replay. 환경 변수 DATA_MODE가 settings.data_mode보다 앞선다."""
    m = os.environ.get("DATA_MODE") or setting or "live"
    return m if m in ("live", "replay") else "live"
