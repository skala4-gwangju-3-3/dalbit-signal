"""AI 시험 공통. DB가 필요한 시험은 is_test=true 신고만 만들고 끝에 archived_at을 채운다. AI 키는 읽지 않는다(live 호출 방지)."""
from __future__ import annotations

import os
import random
import string
from pathlib import Path
from urllib.parse import quote

import psycopg
import pytest
import pytest_asyncio

from app.core import appsettings, db
from app.domain.ai import breaker, cache, recorded

# 비밀 파일(.env) 경로: DALBIT_SECRETS, 없으면 저장소 루트의 .env
ENV_FILE = Path(os.environ.get("DALBIT_SECRETS") or Path(__file__).resolve().parents[3] / ".env")
_DB_NAMES = ("SUPABASE_PROJECT_REF", "SUPABASE_DB_PASSWORD", "SUPABASE_POOLER_HOST")


def _db_url() -> str | None:
    # 로컬 DB(DATABASE_URL=127.0.0.1…, scripts/test_db_local.sh)이면 그대로, 운영은 ALLOW_PROD_DB_TESTS=1 일 때만(tests/conftest.py)
    from tests.conftest import ALLOW_PROD_DB_TESTS, local_dsn

    if (u := local_dsn()) is not None:
        return u
    if not ALLOW_PROD_DB_TESTS:
        return None
    vals = {k: os.environ.get(k) for k in _DB_NAMES}
    if not all(vals.values()) and ENV_FILE.exists():
        for ln in ENV_FILE.read_text(encoding="utf-8").splitlines():
            k, _, v = ln.partition("=")
            if k.strip() in _DB_NAMES and not vals.get(k.strip()):
                vals[k.strip()] = v.strip().strip("\"'")
    if not all(vals.values()):
        return None
    return f"postgresql://postgres.{vals['SUPABASE_PROJECT_REF']}:{quote(str(vals['SUPABASE_DB_PASSWORD']), safe='')}@{vals['SUPABASE_POOLER_HOST']}:6543/postgres?sslmode=require"


@pytest.fixture(autouse=True)
def _clean_ai_env(monkeypatch):
    for k in ("JEV_API_KEY", "OPENAI_API_KEY", "AI_COST_LEDGER", "AI_RECORDED_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AI_MODE", "mock")
    monkeypatch.setenv("AI_ENV", "ci")
    breaker.reset()
    recorded._cache = None
    yield
    breaker.reset()


@pytest_asyncio.fixture
async def dbp(monkeypatch):
    url = _db_url()
    if url is None:
        pytest.skip("DB 접속 정보 없음")
    monkeypatch.setenv("DATABASE_URL", url)
    db._pool = None
    appsettings.invalidate()
    await db.open_pool()
    yield db
    await db.close_pool()
    db._pool = None


def rand_word(n: int = 10) -> str:
    return "".join(random.choice(string.ascii_lowercase) for _ in range(n))


@pytest_asyncio.fixture
async def make_report(dbp):
    """is_test 신고 만들기. 끝에 archived_at 채움(삭제 안 함)."""
    ids: list = []

    # minutes_ago 기본 0: 시험 신고는 운영 DB에 생긴다. 운영 pg_cron 'dalbit-classify'(1분마다)는 접수 20초가 지난
    # 미처리 신고를 집어 가므로, 기본을 1분 전으로 두면 시험이 refine_report 하기 전에 운영 서버가 먼저 처리해
    # 'already'가 나왔다(게이트에서 간헐 실패). 나이가 필요한 묶음 시험만 minutes_ago 를 따로 준다.
    async def _make(text: str, category: str = "noise", urgency: str = "normal", lang: str = "ko", zone_id: str | None = None, minutes_ago: int = 0):
        for attempt in range(5):  # 번호 4자리가 운영의 기존 신고와 우연히 겹치면(reports_public_code_key) 다른 번호로 다시
            try:
                rid = await _insert(text, category, urgency, lang, zone_id, minutes_ago)
                break
            except psycopg.errors.UniqueViolation:
                if attempt == 4:
                    raise
        ids.append(rid)
        return rid

    async def _insert(text: str, category: str, urgency: str, lang: str, zone_id: str | None, minutes_ago: int):
        async with db.tx() as conn:
            cur = await conn.execute("select id, area_id from app.zones where area_id = 'kondae' order by id limit 1" if zone_id is None else "select id, area_id from app.zones where id = %s",
                                     () if zone_id is None else (zone_id,))
            z = await cur.fetchone()
            code = z["id"].replace("-", "") + "-" + "".join(random.choice("0123456789ABCDEFGHJKMNPQRSTVWXYZ") for _ in range(4))
            cur = await conn.execute(
                "insert into app.reports (public_code, zone_id, area_id, lang, text_masked, category, urgency, rule_category, rule_urgency, "
                "ack_due_at, action_due_at, reply_due_at, is_test, created_at) "
                "select %s, %s, %s, %s, %s, %s::app.category, %s::app.urgency, %s::app.category, %s::app.urgency, d.ack_due, d.action_due, d.reply_due, true, "
                "now() - make_interval(mins => %s) from app.due_times(now(), %s::app.urgency) d returning id",
                (code, z["id"], z["area_id"], lang, text, category, urgency, category, urgency, minutes_ago, urgency),
            )
            return (await cur.fetchone())["id"]

    yield _make
    if ids:
        async with db.tx() as conn:
            await conn.execute("update app.reports set archived_at = now() where id = any(%s)", (ids,))


async def get_report(rid):
    async with db.tx() as conn:
        cur = await conn.execute("select *, category::text as category_t, urgency::text as urgency_t from app.reports where id = %s", (rid,))
        return await cur.fetchone()


async def get_events(rid):
    async with db.tx() as conn:
        cur = await conn.execute("select type, detail from app.report_events where report_id = %s order by id", (rid,))
        return await cur.fetchall()


async def get_calls(rid):
    async with db.tx() as conn:
        cur = await conn.execute("select * from app.ai_calls where report_id = %s order by id", (rid,))
        return await cur.fetchall()


__all__ = ["cache"]
