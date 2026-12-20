"""실제 DB 읽기 + 롤백되는 트랜잭션 쓰기. daily_15는 한 번 저장하면 지울 수 없어서 직접 연 연결에서만 쓰고 롤백한다."""
from __future__ import annotations

from datetime import date

import psycopg
import pytest
from _dbenv import needs_db, rollback_conn

from app.core.errors import ApiError
from app.domain.actions import service as actions
from app.domain.signal import engine, inputs, store
from app.domain.signal import rule_v1 as r

DAY = date(2099, 1, 2)  # 먼 날짜(어차피 롤백)
CFG = r.merged_cfg(None)
ALL = ["seongsu-cafe", "kondae"]


async def _cells(conn, what_if=None):  # noqa: ANN001, ANN202
    inp = await inputs.load_inputs(conn, ALL, CFG)
    return inp, engine.compute_cells(inp, ALL, DAY, what_if)


async def _count(conn, run, day=DAY):  # noqa: ANN001, ANN202
    cur = await conn.execute("select count(*)::int as n from app.signals where run = %s::app.signal_run and target_date = %s", (run, day))
    return (await cur.fetchone())["n"]


@needs_db
@pytest.mark.asyncio
async def test_inputs_load_from_real_tables():
    async with rollback_conn() as conn:
        inp, cells = await _cells(conn)
    assert len(inp.zones) == 8 and set(inp.areas) == set(ALL)
    assert len(cells) == 8 * 9  # 구역 8개 × 9시간(18~02시)
    z = {z.zone_id: z for z in inp.zones}
    assert z["SS-1"].sensor_id == "V02Q1940744" and z["KD-2"].sensor_id == "OC3CL200012"
    assert all(0 <= c["score"] <= 100 and c["level"] in ("green", "yellow", "red") and len(c["reason"]) <= 160 for c in cells)


@needs_db
@pytest.mark.asyncio
async def test_daily_15_freeze_is_once_second_call_already_frozen_and_rolled_back():
    async with rollback_conn() as conn:
        _, cells = await _cells(conn)
        written, frozen = await store.freeze_daily15(conn, cells, DAY, ALL)
        assert (written, frozen) == (72, False)
        assert await _count(conn, "daily_15") == 72
        written2, frozen2 = await store.freeze_daily15(conn, cells, DAY, ALL)
        assert (written2, frozen2) == (0, True)  # 두 번째는 쓰지 않고 already_frozen
        assert await _count(conn, "daily_15") == 72
        # 한 상권만 고정돼 있으면 나머지 상권만 쓴다
        other = date(2099, 1, 3)
        part = [c for c in cells if c["area_id"] == "kondae"]
        assert (await store.freeze_daily15(conn, part, other, ["kondae"])) == (36, False)
        w3, f3 = await store.freeze_daily15(conn, cells, other, ALL)
        assert (w3, f3) == (36, False) and await _count(conn, "daily_15", other) == 72
        # 트리거: 고정된 행은 UPDATE·DELETE 불가(저장점 안에서 시험해 트랜잭션을 살린다)
        for sql in ("update app.signals set score = 1 where run = 'daily_15' and target_date = %s", "delete from app.signals where run = 'daily_15' and target_date = %s"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                async with conn.transaction():
                    await conn.execute(sql, (DAY,))
        # 읽기: 고정한 그대로
        got = await store.read_cells(conn, "seongsu-cafe", DAY, "daily_15")
        assert len(got) == 36 and got[0]["zone_id"] == "SS-1" and got[0]["hour"] in (0, 1, 2, 18)
        assert got[0]["weather_multiplier"]["value"] in (0.3, 0.5, 0.8, 0.9, 1.0)
    async with rollback_conn() as conn2:  # 롤백 확인: 실제 DB에는 남지 않았다
        assert await _count(conn2, "daily_15") == 0 and await _count(conn2, "daily_15", date(2099, 1, 3)) == 0


@needs_db
@pytest.mark.asyncio
async def test_live_upsert_overwrites_not_duplicates_and_roundtrips_to_api_shape():
    async with rollback_conn() as conn:
        _, cells = await _cells(conn)
        assert await store.write_live(conn, cells, DAY) == 72
        first = await store.read_cells(conn, "seongsu-cafe", DAY, "live")
        _, cells2 = await _cells(conn, r.WhatIf(congest="붐빔"))
        assert await store.write_live(conn, cells2, DAY) == 72
        assert await _count(conn, "live") == 72  # 덮어쓰기(행이 늘지 않음)
        again = await store.read_cells(conn, "seongsu-cafe", DAY, "live")
        assert [c["score"] for c in again] != [c["score"] for c in first] or all(c["components"]["population"]["score"] == 100 for c in again)
        c0 = again[0]
        assert set(c0["components"]) == {"population", "residential", "noise"}  # weather는 분리됨
        assert "input" in c0["weather_multiplier"]


@needs_db
@pytest.mark.asyncio
async def test_what_if_compute_writes_nothing_to_signals():
    async with rollback_conn() as conn:
        before = (await (await conn.execute("select count(*)::int as n from app.signals")).fetchone())["n"]
        _, cells = await _cells(conn, r.WhatIf(congest="붐빔", temp_c=18.0, precip=False))
        assert all(c["reason"].startswith("가정값 · ") for c in cells)
        after = (await (await conn.execute("select count(*)::int as n from app.signals")).fetchone())["n"]
    assert before == after


@needs_db
@pytest.mark.asyncio
async def test_actions_follow_rule_table_done_once_and_other_store_forbidden():
    """15시 고정 신호 → 가게별 할 일(규칙표) → 이행 한 번 → 두 번째 409, 남의 가게 403. 모두 롤백."""
    async with rollback_conn() as conn:
        _, cells = await _cells(conn)
        # SS-1(한 블록)을 빨강, SS-2는 노랑으로 만든 고정 예보(시험용 값)로 저장한다
        for c in cells:
            if c["zone_id"] == "SS-1" and c["hour"] == 22:
                c["level"], c["score"] = "red", 80.0
            elif c["zone_id"] == "SS-2" and c["hour"] == 21:
                c["level"], c["score"] = "yellow", 55.0
            else:
                c["level"], c["score"] = "green", 10.0
        await conn.execute("update app.zones set residential_adjacency = 'adjacent' where id = 'SS-2'")  # 롤백됨
        await conn.execute("update app.zones set residential_adjacency = 'one_block' where id = 'SS-1'")
        await store.freeze_daily15(conn, cells, DAY, ALL)
        n = await actions.create_for_date(conn, DAY)
        assert n == 3 * 2 + 3 * 1  # SS-1(빨강·한 블록): 수거+통행로 ×3가게, SS-2(노랑·맞닿음): 야외석 ×3가게
        cur = await conn.execute("select zone_id, text, due_time::text as due, level::text as lvl, hour::int as hour from app.actions where target_date = %s order by 1,2", (DAY,))
        rows = await cur.fetchall()
        texts = {(r_["zone_id"], r_["text"]) for r_ in rows}
        assert texts == {("SS-1", "21시 30분 수거 1회 추가"), ("SS-1", "통행로 확보 확인"), ("SS-2", "야외석 22시 정리")}
        assert {r_["hour"] for r_ in rows if r_["zone_id"] == "SS-1"} == {22} and {r_["lvl"] for r_ in rows if r_["zone_id"] == "SS-2"} == {"yellow"}
        # 하루 한 번: 다시 만들어도 늘지 않는다
        await actions.create_for_date(conn, DAY)
        assert (await (await conn.execute("select count(*)::int as n from app.actions where target_date = %s", (DAY,))).fetchone())["n"] == 9
        # 가게별 목록
        cur = await conn.execute("select id, zone_id from app.stores where zone_id in ('SS-1','SS-2') order by id")
        stores = await cur.fetchall()
        mine = next(s for s in stores if s["zone_id"] == "SS-2")
        other = next(s for s in stores if s["zone_id"] == "SS-1")
        items = await actions.list_for_store(conn, mine["id"], DAY)
        assert [i["text"] for i in items] == ["야외석 22시 정리"] and items[0]["due_time"] == "22:00" and items[0]["done_at"] is None
        aid = items[0]["id"]
        with pytest.raises(ApiError) as e:
            await actions.mark_done(conn, aid, other["id"], None)
        assert e.value.status == 403
        done = await actions.mark_done(conn, aid, mine["id"], None)
        assert done["done_at"] is not None and done["id"] == aid
        with pytest.raises(ApiError) as e2:
            await actions.mark_done(conn, aid, mine["id"], None)
        assert (e2.value.status, e2.value.code) == (409, "ALREADY_DONE")
        with pytest.raises(ApiError) as e3:
            await actions.mark_done(conn, "00000000-0000-4000-8000-000000000000", mine["id"], None)
        assert e3.value.status == 404
    async with rollback_conn() as conn2:
        assert (await (await conn2.execute("select count(*)::int as n from app.actions where target_date = %s", (DAY,))).fetchone())["n"] == 0


@needs_db
@pytest.mark.asyncio
async def test_signals_trigger_allows_live_update():
    async with rollback_conn() as conn:
        _, cells = await _cells(conn)
        await store.write_live(conn, cells, DAY)
        await conn.execute("update app.signals set score = 1 where run = 'live' and target_date = %s", (DAY,))  # live는 허용
        cur = await conn.execute("select count(*)::int as n from app.signals where run = 'live' and target_date = %s and score = 1", (DAY,))
        assert (await cur.fetchone())["n"] == 72


@needs_db
@pytest.mark.asyncio
async def test_db_weather_precip_matches_docs_09():
    """0105: DB 설정의 비·눈 계수가 문서·코드 기본값(×0.9)과 같다. 0.3 이면 병합 결과가 DB 값을 따라 문서와 어긋난다(D-01)."""
    async with rollback_conn() as conn:
        cur = await conn.execute("select value from app.settings where key = 'signal'")
        raw = (await cur.fetchone())["value"]
    cfg = r.merged_cfg(raw)
    assert float(cfg["weather"]["precip"]) == 0.9
    assert r.weather_multiplier(15.0, "비", None, cfg) == (0.9, "강수")
    assert r.weather_multiplier(15.0, "없음", 60.0, cfg)[0] == 0.9
