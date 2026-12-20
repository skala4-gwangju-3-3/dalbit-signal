"""달빛야장 1기 6곳 가상 신고(합성데이터) + 시연 초기화(reset) 시험.

단위 시험은 항상 돈다. DB 시험은 **로컬 시험 DB**(YJ_LOCAL_DB=postgresql://…@127.0.0.1:…)가 있을 때만 돈다.
운영 DB에는 절대 붙지 않는다(주소가 localhost/127.0.0.1이 아니면 건너뜀). 시험 DB 만드는 법: YJ_BE_DONE.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core import areas, auth, db
from app.core.areas import YAJANG_IDS
from app.domain.demo import synthetic
from app.routers.public import banner_text

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
# 기존 120건 고정 확인값: 달빛야장 변경 전(ce9d368) build_rows(NOW)의 sha256. 바뀌면 안 된다.
BASE_GOLDEN = "fb521f50659085a39f5b1286a1cd0e238a796a8d4dde2f7010097eabddc50e13"
CODE_RE = re.compile(r"^(KM|SO|SM|SR|CS|SB)1-[0-9A-HJKMNP-TV-Z]{4}$")


def _digest(rows) -> str:  # noqa: ANN001
    return hashlib.sha256(json.dumps(rows, default=str, sort_keys=True).encode()).hexdigest()


# ---------- 단위 ----------


def test_base_120_rows_unchanged():
    assert _digest(synthetic.build_rows(NOW)) == BASE_GOLDEN


def test_yajang_rows_cover_six_areas_with_20_to_22_each():
    rows = synthetic.build_yajang_rows(NOW)
    assert len(rows) == synthetic.YJ_COUNT == 127
    per = Counter(r["zone"] for r in rows)
    assert set(per) == {"KM-1", "SO-1", "SM-1", "SR-1", "CS-1", "SB-1"}
    assert all(20 <= n <= 22 for n in per.values())
    assert len({r["code"] for r in rows}) == len(rows) and all(CODE_RE.match(r["code"]) for r in rows)
    assert all(NOW - timedelta(days=15) < r["created"] < NOW for r in rows)
    st = Counter(r["status"] for r in rows)  # 처리할 것(assigned·acked) 몇 건, 이관 몇 건, 회신 완료 다수
    assert st["replied"] > 0.6 * len(rows) and 12 <= st["assigned"] + st["acked"] <= 18 and 12 <= st["escalated"] <= 18
    assert all(r["created"] > NOW - timedelta(hours=3, minutes=20) for r in rows if r["status"] in ("assigned", "acked"))
    assert all(r["created"] < NOW - timedelta(hours=24) for r in rows if r["status"] in ("replied", "escalated"))
    assert synthetic.build_yajang_rows(NOW) == rows  # 같은 세대는 같은 결과


def test_extra_rows_cover_three_areas_with_four_zones_each():
    rows = synthetic.build_extra_rows(NOW)
    assert len(rows) == synthetic.EXTRA_COUNT == 75
    per = Counter(r["zone"][:2] for r in rows)
    assert per == {"SD": 26, "GR": 25, "CD": 24}
    assert {r["zone"] for r in rows} == {f"{p}-{n}" for p in ("SD", "GR", "CD") for n in range(1, 5)}
    assert len({r["code"] for r in rows}) == 75 and all(re.match(r"^(SD|GR|CD)[1-4]-[0-9A-HJKMNP-TV-Z]{4}$", r["code"]) for r in rows)
    assert all(NOW - timedelta(days=15) < r["created"] < NOW for r in rows)
    assert synthetic.build_extra_rows(NOW) == rows
    base = {r["code"] for r in synthetic.build_rows(NOW)}
    assert not base & {r["code"] for r in rows}
    assert not {r["code"] for r in rows} & {r["code"] for r in synthetic.build_yajang_rows(NOW)}


def test_yajang_codes_never_collide_with_base_or_taken():
    base = {r["code"] for r in synthetic.build_rows(NOW)}
    g0 = synthetic.build_yajang_rows(NOW, 0)
    assert not base & {r["code"] for r in g0}
    g1 = synthetic.build_yajang_rows(NOW, 1, taken={r["code"] for r in g0})
    assert not {r["code"] for r in g0} & {r["code"] for r in g1}


def test_yajang_zone_ids_match_area_prefix_and_total_count():
    assert tuple(a for a, _, _ in synthetic.YJ_AREAS) == YAJANG_IDS
    assert synthetic.total_count(False) == 195 and synthetic.total_count(True) == 322


def test_banner_count_follows_constant():
    b = "시연 중입니다. 가상 민원 195건(합성데이터)이 섞여 있습니다."
    assert "가상 민원 195건(" in (banner_text(b, False) or "")
    assert "가상 민원 322건(합성데이터)" in (banner_text(b, True) or "")
    assert banner_text(None, True) is None


# ---------- DB(로컬 시험 DB 전용) ----------

LOCAL = os.environ.get("YJ_LOCAL_DB", "")
needs_local_db = pytest.mark.skipif(
    not LOCAL or not any(h in LOCAL for h in ("@localhost", "@127.0.0.1", "@[::1]")),
    reason="로컬 시험 DB(YJ_LOCAL_DB, 127.0.0.1)가 없어 건너뜀 — 운영 DB에는 붙지 않는다",
)


@asynccontextmanager
async def _client(monkeypatch, switch: str):  # noqa: ANN001, ANN201
    import httpx

    from app.core import appsettings
    from app.main import app

    monkeypatch.setenv("DATABASE_URL", LOCAL)
    monkeypatch.setenv("YAJANG_AREAS", switch)
    monkeypatch.setattr(db, "_pool", None)
    appsettings.invalidate()
    ops = auth.Principal(user_id=uuid4(), role="ops", display_name="시험", store_id=None, area_ids=list(areas.AREA_IDS))

    async def _auth(request):  # noqa: ANN001, ANN202
        return ops

    monkeypatch.setattr(auth, "authenticate", _auth)
    await db.open_pool()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await db.close_pool()
    monkeypatch.setattr(db, "_pool", None)


async def _q(sql: str, *args):  # noqa: ANN002, ANN202
    import psycopg
    from psycopg.rows import dict_row

    async with await psycopg.AsyncConnection.connect(LOCAL, row_factory=dict_row, autocommit=True) as c:
        cur = await c.execute(sql, args or None)
        return await cur.fetchall() if cur.description else []


async def _counts():  # noqa: ANN202
    rows = await _q(
        "select (area_id = any(%s)) as yj, count(*)::int n, count(distinct public_code)::int codes from app.reports "
        "where is_synthetic and archived_at is null group by 1", list(YAJANG_IDS))
    return {("yj" if r["yj"] else "base"): r["n"] for r in rows}


async def _clean():  # noqa: ANN202
    """시험 DB 전용 정리. 추가만 가능 트리거(append-only)를 이 연결에서만 끈다(session_replication_role=replica, 시험 DB 슈퍼유저)."""
    import psycopg

    async with await psycopg.AsyncConnection.connect(LOCAL, autocommit=True) as c:
        await c.execute("set session_replication_role = replica")
        for t in ("replies", "notifications", "report_events"):
            await c.execute(f"delete from app.{t} where report_id in (select id from app.reports where is_synthetic or is_demo_case)")
        await c.execute("delete from app.reports where is_synthetic or is_demo_case")


@needs_local_db
@pytest.mark.asyncio
async def test_reset_switch_on_adds_127_and_is_idempotent(monkeypatch):
    await _clean()
    try:
        async with _client(monkeypatch, "1") as c:
            r1 = await c.post("/api/v1/demo/reset")
            assert r1.status_code == 200, r1.text
            assert r1.json()["synthetic_count"] == 322
            assert await _counts() == {"base": 195, "yj": 127}
            first = {r["public_code"] for r in await _q("select public_code from app.reports where is_synthetic")}
            for _ in range(3):  # 두 번 이상 연속 초기화해도 그대로(중복·번호 충돌 없음)
                r = await c.post("/api/v1/demo/reset")
                assert r.status_code == 200, r.text
                assert r.json()["synthetic_count"] == 322
            assert await _counts() == {"base": 195, "yj": 127}
            assert {r["public_code"] for r in await _q("select public_code from app.reports where is_synthetic and archived_at is null")} == first
            # 1기 6곳 모두 가상 신고·회신이 있고 합성 표시가 붙어 있다
            per = {r["area_id"]: r["n"] for r in await _q(
                "select area_id, count(*)::int n from app.reports where is_synthetic and archived_at is null and area_id = any(%s) group by 1", list(YAJANG_IDS))}
            assert set(per) == set(YAJANG_IDS) and all(20 <= n <= 22 for n in per.values())
            assert (await _q("select count(*)::int n from app.replies x join app.reports r on r.id = x.report_id where r.is_synthetic and r.area_id = any(%s)", list(YAJANG_IDS)))[0]["n"] > 0
            cfg = await c.get("/api/v1/public/config")
            assert "가상 민원 322건(합성데이터)" in cfg.json()["demo_banner"]
    finally:
        await _clean()


@needs_local_db
@pytest.mark.asyncio
async def test_reset_switch_off_keeps_five_areas_only_and_archives_leftover(monkeypatch):
    await _clean()
    try:
        async with _client(monkeypatch, "0") as c:
            r = await c.post("/api/v1/demo/reset")
            assert r.status_code == 200 and r.json()["synthetic_count"] == 195
            assert await _counts() == {"base": 195}  # 꺼짐: 1기 가상 신고 0건
            assert "가상 민원 195건(합성데이터)" in (await c.get("/api/v1/public/config")).json()["demo_banner"]
        async with _client(monkeypatch, "1") as c:
            assert (await c.post("/api/v1/demo/reset")).json()["synthetic_count"] == 322
        async with _client(monkeypatch, "0") as c:  # 켰다 끄고 초기화 → 1기 것은 보관 처리, 기존 195건은 그대로
            assert (await c.post("/api/v1/demo/reset")).json()["synthetic_count"] == 195
            assert await _counts() == {"base": 195}
        async with _client(monkeypatch, "1") as c:  # 다시 켜면 보관된 번호를 피해 새로 127건(번호 충돌 500 없음)
            r = await c.post("/api/v1/demo/reset")
            assert r.status_code == 200, r.text
            assert r.json()["synthetic_count"] == 322 and await _counts() == {"base": 195, "yj": 127}
            codes = await _q("select public_code, count(*) over (partition by public_code) n from app.reports where is_synthetic")
            assert all(x["n"] == 1 for x in codes) and len(codes) == 195 + 127 * 2
    finally:
        await _clean()
