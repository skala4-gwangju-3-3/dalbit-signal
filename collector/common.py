"""적재 공통 도우미: 경로, 비밀 파일 파싱, DB 접속(세션 모드 5432).

비밀값은 어디에도 출력하지 않는다. get_secret()은 값을 돌려줄 뿐 로그를 남기지 않는다.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg

R = Path(os.environ.get("DALBIT_ROOT", "<local>"))
REPO = R / "dalbit-app"
RAW = R / "작업기록" / "분석" / "원자료"
SECRETS_PATH = Path(os.environ.get("DALBIT_SECRETS", str(R / "본선준비" / "비밀" / ".env")))
ARCHIVE_DIR = R / "본선준비" / "데이터" / "수집"
DOCS_LOG = REPO / "docs" / "적재_기록.md"

_cache: dict[str, str] | None = None


def parse_env_text(text: str) -> dict[str, str]:
    """KEY=VALUE 줄을 파싱한다. 주석(#)·빈 줄 무시, 값 양끝 따옴표 제거, `export ` 접두어 허용."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if val[:1] in ("\"", "'") and val[0] in val[1:]:
            val = val[1 : val.index(val[0], 1)]  # 따옴표로 감싼 값(뒤의 주석은 버림)
        elif " #" in val:  # 따옴표 없는 값 뒤의 줄 끝 주석
            val = val.split(" #", 1)[0].rstrip()
        if key:
            out[key] = val
    return out


def load_secrets() -> dict[str, str]:
    global _cache
    if _cache is None:
        _cache = parse_env_text(SECRETS_PATH.read_text(encoding="utf-8"))
    return _cache


def get_secret(name: str) -> str:
    """값을 돌려준다(출력 금지). 환경 변수가 있으면 그것을 먼저 쓴다."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        return load_secrets()[name]
    except KeyError as e:
        raise RuntimeError(f"비밀 파일에 {name} 이(가) 없다") from e


def connect(autocommit: bool = False) -> psycopg.Connection:
    """세션 모드(5432) 접속. user=postgres.<ref>, sslmode=require. 서버 쪽 prepare 끔(풀러 안전)."""
    host = get_secret("SUPABASE_POOLER_HOST")
    ref = get_secret("SUPABASE_PROJECT_REF")
    pw = get_secret("SUPABASE_DB_PASSWORD")
    conn = psycopg.connect(
        host=host,
        port=5432,
        user=f"postgres.{ref}",
        password=pw,
        dbname="postgres",
        sslmode="require",
        application_name="dalbit-collector",
        autocommit=autocommit,
        prepare_threshold=None,
    )
    return conn


def append_log_section(title: str, body: str, path: Path = DOCS_LOG) -> None:
    """docs/적재_기록.md 에서 `## <title>` 절을 통째로 교체(없으면 끝에 추가). 멱등."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.exists() else "# 적재 기록\n"
    marker = f"## {title}\n"
    block = marker + body.rstrip() + "\n"
    if marker in text:
        head, _, rest = text.partition(marker)
        nxt = rest.find("\n## ")
        tail = rest[nxt + 1 :] if nxt >= 0 else ""
        text = head + block + ("\n" + tail if tail else "")
    else:
        text = text.rstrip() + "\n\n" + block
    path.write_text(text, encoding="utf-8")
