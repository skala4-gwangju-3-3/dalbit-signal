"""적재 공통 도우미: 경로, 비밀 파일 파싱, DB 접속(세션 모드 5432).

비밀값은 어디에도 출력하지 않는다. get_secret()은 값을 돌려줄 뿐 로그를 남기지 않는다.
"""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

import psycopg

REPO = Path(__file__).resolve().parents[1]  # 저장소 루트
R = Path(os.environ.get("DALBIT_ROOT") or REPO.parent)  # 원자료·보관 자료를 두는 상위 폴더
RAW = Path(os.environ.get("DALBIT_RAW_DIR") or R / "data" / "source")  # 내려받은 원자료(인허가·생활인구·S-DoT·장소 영역). 저장소 밖


def require_raw(path: Path) -> None:
    """원자료 입력이 없으면 어느 환경 변수를 정할지 알려 주고 끝낸다. import 때가 아니라 입력을 읽을 때(실행 시점) 부른다."""
    if path.exists():
        return
    if os.environ.get("DALBIT_RAW_DIR"):
        raise SystemExit(f"원자료를 찾을 수 없다: {path} (DALBIT_RAW_DIR={RAW} 아래에 있어야 한다)")
    raise SystemExit(
        f"원자료를 찾을 수 없다: {path}\n"
        f"기본 경로({RAW})에 파일이 없다. 원자료가 있는 폴더를 환경 변수 DALBIT_RAW_DIR 로 정한다"
        " (기본은 DALBIT_ROOT/data/source, DALBIT_ROOT 기본은 저장소의 상위 폴더)."
    )


SECRETS_PATH = Path(os.environ.get("DALBIT_SECRETS") or REPO / ".env")  # 비밀 파일(.env). 값은 출력하지 않는다
ARCHIVE_DIR = Path(os.environ.get("DALBIT_DATA_DIR") or R / "data" / "raw")  # 수집 원자료(저장소 밖)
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


# 달빛야장 6곳(2026년 9월 선정, P22). AREAS 와 **따로** 둔다. AREAS 에 넣으면 load_places.py·load_archive.py 의
# POI 사전이 덮어써져 기존 5곳의 경계·보관 자료가 망가진다. 이 표는 load_sdot.py·compute_residential.py 만 본다.
# id → (접두어, 인구를 빌리는 상권 id 또는 None, 주거 비율 행정동 코드 8자리 또는 None, 행정동 이름)
# 상봉 행정동은 D0 코드 대조 뒤 확정이라 비워 둔다(compute_residential.py --area-dongs 로 직접 준다).
YJ_AREAS: dict[str, tuple[str, str | None, str | None, str]] = {
    "yj-kondae-mat": ("KM", "kondae", "11215710", "화양동"),
    "yj-sadang-orak": ("SO", "sadang", "11620630", "남현동"),
    "yj-sadang1": ("SM", "sadang", "11590620", "사당1동"),
    "yj-serosu": ("SR", "garosu", "11680510", "신사동"),
    "yj-changdong-st": ("CS", "changdong", "11320514", "창4동"),
    "yj-sangbong": ("SB", None, None, "상봉2동"),
}
YJ_ALIAS = "yajang"  # --areas yajang → 새 6곳 모두


def parse_area_ids(text: str | None, default: tuple[str, ...]) -> list[str]:
    """'--areas' 값 → 상권 id 목록. 기존 5곳(AREAS)과 달빛야장 6곳(YJ_AREAS)을 모두 받는다.
    'all' 은 기존 5곳만(예전 동작 유지), 'yajang' 은 새 6곳 전부. 섞어 쓸 수 있다(예: 'kondae,yajang').
    표에 없는 이름은 오류."""
    if not text:
        return list(default)
    ids: list[str] = []
    for t in (x.strip() for x in text.split(",")):
        if not t:
            continue
        if t == "all":
            ids += list(AREAS)
        elif t == YJ_ALIAS:
            ids += list(YJ_AREAS)
        else:
            ids.append(t)
    bad = [i for i in ids if i not in AREAS and i not in YJ_AREAS]
    if bad:
        raise SystemExit(f"모르는 상권: {bad} (가능: {', '.join([*AREAS, *YJ_AREAS])}, all, {YJ_ALIAS})")
    return list(dict.fromkeys(ids))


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


def private_tmp_dir(name: str = "dalbit-collector") -> Path:
    """내 소유 0700 임시 폴더(같은 PC 의 다른 사용자가 /tmp 에 같은 이름을 미리 만들어 두는 일을 막는다).

    load_permits 가 쓴 검증 결과를 write_report 가 읽는 것처럼 실행 사이에 이어 쓰는 파일을 둔다. 이름은 사용자별로 다르다.
    이미 있는 폴더가 심볼릭 링크이거나 남의 것이거나 0700 이 아니면 쓰지 않고 중단한다.
    """
    d = Path(tempfile.gettempdir()) / f"{name}-{os.getuid()}"
    try:
        d.mkdir(mode=0o700)
    except FileExistsError:
        pass
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise RuntimeError(f"임시 폴더를 믿을 수 없다(링크이거나 남의 것이거나 권한이 0700 이 아님): {d}")
    return d
