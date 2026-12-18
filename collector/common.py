"""적재 공통 도우미: 경로, 비밀 파일 파싱, DB 접속(세션 모드 5432).

비밀값은 어디에도 출력하지 않는다. get_secret()은 값을 돌려줄 뿐 로그를 남기지 않는다.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg

REPO = Path(__file__).resolve().parents[1]  # 저장소 루트
R = Path(os.environ.get("DALBIT_ROOT") or REPO.parent)  # 원자료·보관 자료를 두는 상위 폴더
RAW = R / "작업기록" / "분석" / "원자료"
SECRETS_PATH = Path(os.environ.get("DALBIT_SECRETS") or REPO / ".env")  # 비밀 파일(.env). 값은 출력하지 않는다
ARCHIVE_DIR = Path(os.environ.get("DALBIT_DATA_DIR") or R / "본선준비" / "데이터" / "수집")  # 수집 원자료(저장소 밖)
DOCS_LOG = REPO / "docs" / "적재_기록.md"

# 운영 상권(순서 = 화면 순서). 적재 도구는 모두 이 표를 본다(처음 2곳에서 5곳으로 늘렸다).
# id → (OA-21285 POI 코드, 서울시 실시간 장소명(citydata AREA_NM), 가게 이름 앞 짧은 이름)
AREAS: dict[str, tuple[str, str, str]] = {
    "seongsu-cafe": ("POI068", "성수카페거리", "성수"),
    "kondae": ("POI015", "건대입구역", "건대"),
    "sadang": ("POI029", "사당역", "사당"),
    "garosu": ("POI059", "가로수길", "가로수길"),
    "changdong": ("POI079", "창동 신경제 중심지", "창동"),
}
FIRST_AREAS = ("seongsu-cafe", "kondae")  # 12/16까지 운영하던 두 곳(이미 적재 끝)
NEW_AREAS = ("sadang", "garosu", "changdong")  # 나중에 더한 세 곳


def parse_areas(text: str | None, default: tuple[str, ...]) -> list[str]:
    """'--areas sadang,garosu' 또는 'all' → 상권 id 목록(표에 없는 이름은 오류)."""
    if not text:
        return list(default)
    if text.strip() == "all":
        return list(AREAS)
    ids = [t.strip() for t in text.split(",") if t.strip()]
    bad = [i for i in ids if i not in AREAS]
    if bad:
        raise SystemExit(f"모르는 상권: {bad} (가능: {', '.join(AREAS)})")
    return ids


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
