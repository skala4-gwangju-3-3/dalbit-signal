"""API 전수 시험 공통(운영 주소 대상).

- 비밀(.env, generated.env, demo_accounts.env)은 DALBIT_SECRETS(.env 경로, 기본: 저장소 루트의 .env)와 같은 폴더의 파일에서 읽어 환경 변수로만 쓴다. 값은 찍지 않는다.
- 운영에는 1초 1건 수준으로만 보낸다: Api.call 이 요청 사이 간격을 지킨다(기본 0.6초, QA_GAP_S).
- 시험이 만든 신고는 글 앞에 QA_TAG 를 붙이고, 세션 끝에 DB에서 is_test 표시 + 보관 처리한다(삭제하지 않음).
- 응답 모양은 contracts/openapi.yaml 과 jsonschema 로 대조한다(api/tests/contract.py 재사용).
"""
from __future__ import annotations

import os
import re
import sys
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]  # dalbit-app
sys.path.insert(0, str(ROOT / "api"))
sys.path.insert(0, str(ROOT / "scripts"))
import prod_guard  # noqa: E402  (운영 DB 가드: scripts/prod_guard.py)
from tests.contract import validate_response, validate_schema

SECRETS_ENV = Path(os.environ.get("DALBIT_SECRETS") or ROOT / ".env")
SECRETS = SECRETS_ENV.resolve().parent
BASE = os.environ.get("BASE_URL", "https://dalbit-signal.vercel.app").rstrip("/")
GAP_S = float(os.environ.get("QA_GAP_S", "0.6"))
# 로컬 서버(scripts/run_api_local.sh 등)를 TRUST_PROXY_HEADERS=1 로 띄웠다면 X-Real-IP 를 읽는다. 시험이 만드는 신고마다 다른 IP 를 보내
# 같은 IP 10분 20대 한도(새 기기 쿠키 발급·쿠키 없는 접수)에 걸리지 않게 한다. 운영 한도는 그대로이고(운영 Vercel 은 이 헤더를 덮어쓴다) 운영 주소에는 보내지 않는다.
LOCAL_BASE = any(h in BASE for h in ("127.0.0.1", "localhost", "[::1]"))
TEAM_DEVICE = os.environ.get("QA_TEAM_DEVICE") == "1"  # 운영 주소에서 새 기기 한도를 피하려면 켠다(ops 로그인으로 팀 기기 쿠키를 받는다. 운영 DB 에 팀 기기 한 줄이 생긴다)
QA_TAG = "[QA시험]"
CSRF = {"X-Requested-With": "dalbit-web"}
ROLES = ("merchant1", "merchant2", "duty", "ops", "gu")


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


def pytest_configure(config: pytest.Config) -> None:
    """셸에 원격(운영) DB 접속 정보가 있으면 ALLOW_PROD_DB_TESTS=1 없이는 시작하지 않는다(DB 대조·정리가 postgres 권한으로 운영 DB 를 건드린다)."""
    if msg := prod_guard.refusal():
        pytest.exit(f"중단: {msg}", returncode=2)


def dsn() -> str:
    prod_guard.require()
    local = os.environ.get("DATABASE_URL", "")
    if any(h in local.split("@")[-1].split("/")[0].split(":")[0] for h in ("127.0.0.1", "localhost", "::1")):
        return local  # 로컬 DB(scripts/test_db_local.sh 의 DB + 로컬 API)로 전수 시험을 돌릴 때
    return (
        f"postgresql://postgres.{os.environ['SUPABASE_PROJECT_REF']}:{quote(os.environ['SUPABASE_DB_PASSWORD'], safe='')}"
        f"@{os.environ['SUPABASE_POOLER_HOST']}:5432/postgres?sslmode=require"
    )


def sql(q: str, params: Any = None) -> list[dict[str, Any]]:
    """DB 대조용 읽기(정리 외에는 쓰기 금지)."""
    with psycopg.connect(dsn(), row_factory=dict_row, autocommit=True) as conn:
        cur = conn.execute(q, params)
        return cur.fetchall() if cur.description else []


CREATED: list[str] = []
TIMINGS: dict[str, list[float]] = {}


def targets_prod() -> bool:
    """운영을 가리키는가: 주소가 localhost가 아니거나, DB가 원격(운영 Supabase 하나뿐)이면 운영이다."""
    local = ("localhost", "127.0.0.1", "[::1]")
    db_host = os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_POOLER_HOST", "")
    return not any(h in BASE for h in local) or (bool(db_host) and not any(h in db_host for h in local))


ALLOW_PROD_RESET = os.environ.get("ALLOW_PROD_RESET") == "1"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """reset(시연 초기화·시간 이동)·lockout(IP 잠금) 표식 시험은 운영이면 ALLOW_PROD_RESET=1 일 때만 돈다."""
    if ALLOW_PROD_RESET or not targets_prod():
        return
    skip = pytest.mark.skip(reason="운영 시연판 보호: reset·lockout 시험은 ALLOW_PROD_RESET=1 일 때만(qa/README_QA.md)")
    for item in items:
        if item.get_closest_marker("reset") or item.get_closest_marker("lockout"):
            item.add_marker(skip)


def _label(method: str, path: str) -> str:
    """지연 집계 이름. QR 토큰·신고 번호·id 는 지운다(로그에 남기지 않는다)."""
    p = path.split("?")[0]
    p = re.sub(r"/zones/[^/]+", "/zones/{qr}", p)
    p = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "{id}", p)
    p = re.sub(r"/reports/[A-Z0-9]{2,4}-[A-Z0-9]{3,5}", "/reports/{code}", p)
    p = re.sub(r"/notifications/\d+", "/notifications/{nid}", p)
    return f"{method} {p}"


class Api:
    """간격을 지키는 httpx 클라이언트. role=None 이면 비로그인. cookies 는 역할마다 따로."""

    _last = 0.0

    def __init__(self, role: str | None = None, session: str | None = None, fresh_ip: bool = False):
        self.role = role
        self.c = httpx.Client(base_url=BASE, timeout=30, headers={"User-Agent": "dalbit-qa-a/1"}, follow_redirects=False)
        if fresh_ip and LOCAL_BASE:  # 로컬 서버 한정: 이 클라이언트만의 IP
            self.c.headers["X-Real-IP"] = f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.{1 + uuid.uuid4().int % 250}"
        if session:
            self.c.cookies.set("dalbit_session", session, domain=httpx.URL(BASE).host)

    def call(self, method: str, path: str, *, csrf: bool = True, label: str | None = None, **kw: Any) -> httpx.Response:
        wait = GAP_S - (time.time() - Api._last)
        if wait > 0:
            time.sleep(wait)
        headers = dict(kw.pop("headers", {}) or {})
        if self.role and csrf and method.upper() != "GET":
            headers.update(CSRF)
        t = time.perf_counter()
        r = self.c.request(method, path, headers=headers, **kw)
        TIMINGS.setdefault(label or _label(method, path), []).append((time.perf_counter() - t) * 1000)
        Api._last = time.time()
        return r

    def get(self, path: str, **kw: Any) -> httpx.Response:
        return self.call("GET", path, **kw)

    def post(self, path: str, **kw: Any) -> httpx.Response:
        return self.call("POST", path, **kw)


def login_cookie(role: str) -> str:
    a = Api()
    r = a.post("/api/v1/auth/login", json={"email": os.environ[f"DEMO_EMAIL_{role}"], "password": os.environ[f"DEMO_PASSWORD_{role}"]}, headers=CSRF)
    assert r.status_code == 200, f"로그인 실패 {role}: HTTP {r.status_code}"
    validate_response("login", 200, r.json())
    c = r.cookies.get("dalbit_session")
    assert c, "세션 쿠키 없음"
    return c


@pytest.fixture(scope="session")
def sessions() -> dict[str, str]:
    return {role: login_cookie(role) for role in ROLES}


@pytest.fixture(scope="session")
def api(sessions: dict[str, str]):
    """api('ops') → 그 역할 클라이언트, api(None) → 비로그인."""
    cache: dict[str | None, Api] = {}

    def get(role: str | None) -> Api:
        if role not in cache:
            cache[role] = Api(role, sessions[role] if role else None)
        return cache[role]

    return get


def yajang_on() -> bool:
    """운영 스위치 features.yajang (공개 /api/v1/public/config)."""
    import httpx

    r = httpx.get(f"{BASE}/api/v1/public/config", timeout=30)
    return bool(r.json().get("features", {}).get("yajang"))


def area_ids_db() -> list[str]:
    """운영 상권 id(5곳). 수는 DB(app.areas)에서, 순서는 API 기준(app/core/areas.py AREA_IDS)."""
    from app.core.areas import AREA_ORDER

    ids = [r["id"] for r in sql("select id from app.areas")]
    if not yajang_on():  # 스위치 끔이면 달빛야장 1기(yj-*)는 DB에 있어도 API에 안 나온다
        ids = [a for a in ids if not a.startswith("yj-")]
    return sorted(ids, key=lambda a: (AREA_ORDER.index(a) if a in AREA_ORDER else len(AREA_ORDER), a))


@pytest.fixture(scope="session")
def qr() -> str:
    return sql("select qr_token from app.zones where id = 'SS-2'")[0]["qr_token"]


_TEAM_COOKIE: list[str] = []


def _team_cookie() -> str | None:
    """QA_TEAM_DEVICE=1 일 때 한 번만 ops 로그인 → /demo/device 로 팀 기기 쿠키를 받아 재사용한다."""
    if not _TEAM_COOKIE:
        a = Api("ops", login_cookie("ops"))
        r = a.post("/api/v1/demo/device", json={"label": "qa-api-full"})
        _TEAM_COOKIE.append(r.cookies.get("dalbit_team") or "" if r.status_code == 200 else "")
    return _TEAM_COOKIE[0] or None


def new_report(qr_token: str, text: str, lang: str = "ko", client: Api | None = None, key: str | None = None) -> dict[str, Any]:
    """시험 신고 하나(글 앞 QA_TAG). 새 기기(쿠키)로 보낸다 → 기기 한도에 안 걸린다. 로컬 서버면 신고마다 다른 IP(X-Real-IP)로, 운영이면 QA_TEAM_DEVICE=1 일 때 팀 기기 쿠키로 같은 IP 한도를 피한다. 번호는 정리 목록에 넣는다."""
    c = client or Api(fresh_ip=True)
    if client is None:
        if TEAM_DEVICE and not LOCAL_BASE and (tc := _team_cookie()):
            c.c.cookies.set("dalbit_team", tc, domain=httpx.URL(BASE).host)  # 팀 기기: 접수 한도 면제(운영 한도는 그대로)
        else:
            c.get(f"/api/v1/public/zones/{qr_token}")  # 기기 쿠키
    r = c.post("/api/v1/public/reports", json={"qr_token": qr_token, "text": f"{QA_TAG} {text}", "lang": lang}, headers={"Idempotency-Key": key or str(uuid.uuid4())})
    assert r.status_code == 201, r.text[:200]
    b = r.json()
    CREATED.append(b["public_code"])
    return b


def fresh_window(window_s: int, need_s: float) -> None:
    """DB 한도(app.rl_hit)는 고정 창(10분 창은 :00·:10·…, 1분 창은 매분 0초)으로 센다. 연속 요청이 창 경계를 넘으면 수가 0부터
    다시 세져 429가 안 난다(시험이 가끔 실패). 남은 시간이 need_s보다 짧으면 다음 창이 시작될 때까지 기다린다."""
    left = window_s - time.time() % window_s
    if left < need_s:
        time.sleep(left + 1.5)


def report_id(code: str) -> str:
    return str(sql("select id from app.reports where public_code = %s", (code,))[0]["id"])


@pytest.fixture(scope="session", autouse=True)
def _cleanup() -> Iterator[None]:
    yield
    if CREATED:
        with psycopg.connect(dsn(), autocommit=True) as conn:
            conn.execute(
                "update app.notifications set voided_at = now() where voided_at is null and report_id in "
                "(select id from app.reports where public_code = any(%s) and not is_demo_case)",
                (CREATED,),
            )
            cur = conn.execute(
                "update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) "
                "where public_code = any(%s) and not is_demo_case and not is_synthetic",
                (CREATED,),
            )
            print(f"\n[정리] 시험 민원 {cur.rowcount}건 is_test·보관 처리")
    if TIMINGS:
        print("\n[지연 ms] " + "; ".join(f"{k} n={len(v)} p50={sorted(v)[len(v) // 2]:.0f} max={max(v):.0f}" for k, v in sorted(TIMINGS.items())))


__all__ = ["CREATED", "QA_TAG", "Api", "fresh_window", "new_report", "report_id", "sql", "validate_response", "validate_schema"]
