"""`.env.example`가 코드가 읽는 이름과 어긋나지 않는지 본다(R3R-07). 이름만 보고 값은 읽지 않는다."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
READ = (
    re.compile(r"\b(?:environ|env)\.get\(\s*\"([A-Z][A-Z0-9_]+)\""),  # env = os.environ 별칭으로 읽는 곳(config.py)도 본다(V2-05)
    re.compile(r"environ\[\s*\"([A-Z][A-Z0-9_]+)\""),
    re.compile(r"getenv\(\s*\"([A-Z][A-Z0-9_]+)\""),
)
PLATFORM = ("VERCEL",)  # Vercel 이 직접 넣는 값이라 예시에 두지 않는다


def _code_names() -> set[str]:
    names: set[str] = set()
    for p in (ROOT / "api" / "app").rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        for rx in READ:
            names |= set(rx.findall(text))
    return {n for n in names if not n.startswith(PLATFORM)}


def _example() -> str:
    return (ROOT / ".env.example").read_text(encoding="utf-8")


def test_api_env_names_are_in_example() -> None:
    have = set(re.findall(r"^([A-Z][A-Z0-9_]+)=", _example(), re.M))
    missing = sorted(_code_names() - have)
    assert not missing, f"api/app 이 읽는데 .env.example 에 없는 이름: {missing}"


def test_trust_proxy_headers_comment_matches_code() -> None:
    """http.py 는 X-Forwarded-For 가 아니라 x-vercel-forwarded-for·x-real-ip 를 읽는다."""
    line = next(ln for ln in _example().splitlines() if ln.startswith("TRUST_PROXY_HEADERS="))
    assert "X-Real-IP" in line
    assert "X-Forwarded-For 를 믿는다" not in line


def test_alias_reads_are_seen() -> None:
    """V2-05: `env = os.environ; env.get("X")` 로 읽는 이름도 잡는다. 이 시험이 DALBIT_COMMIT_SHA 를 못 보던 것을 막는다."""
    assert "DALBIT_COMMIT_SHA" in _code_names()


def test_collector_raw_dir_is_documented() -> None:
    """V1-09: 수집 도구의 원자료 폴더 변수(기본 경로가 바뀌었다)를 예시에 둔다."""
    assert re.search(r"^DALBIT_RAW_DIR=", _example(), re.M)
    assert "DALBIT_RAW_DIR" in (ROOT / "collector" / "common.py").read_text(encoding="utf-8")
