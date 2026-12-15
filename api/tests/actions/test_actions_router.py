"""예방 조치 라우터: 계약 스키마, 내 가게만, 한 번만 완료(409), 남의 가게 403, preview 저장 0."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "signal"))
from _dbenv import STORE_SS1, STORE_SS2, client_in_tx, needs_db, principal  # noqa: E402
from _schema import assert_valid  # noqa: E402

from app.domain.actions import service as actions  # noqa: E402
from app.domain.signal import engine, inputs, store  # noqa: E402
from app.domain.signal import rule_v1 as r  # noqa: E402

DAY = date(2099, 1, 2)
ALL = ["seongsu-cafe", "kondae"]


async def _seed(conn):  # noqa: ANN001, ANN202
    """SS-2를 15시 고정 노랑(주택가 맞닿음)으로 만들어 저장하고 할 일을 만든다(롤백됨)."""
    inp = await inputs.load_inputs(conn, ALL, r.merged_cfg(None))
    cells = engine.compute_cells(inp, ALL, DAY)
    for c in cells:
        yellow = c["zone_id"] == "SS-2" and c["hour"] == 22
        c["level"], c["score"] = ("yellow", 55.0) if yellow else ("green", 5.0)
    await conn.execute("update app.zones set residential_adjacency = 'adjacent' where id = 'SS-2'")
    await store.freeze_daily15(conn, cells, DAY, ALL)
    return await actions.create_for_date(conn, DAY)


@needs_db
@pytest.mark.asyncio
async def test_list_done_flow_and_errors(monkeypatch):
    async with client_in_tx(monkeypatch, principal("merchant", STORE_SS2)) as (c, conn):
        assert await _seed(conn) == 3  # SS-2 가게 3곳 × 야외석 1건
        res = await c.get("/api/v1/actions", params={"date": DAY.isoformat()})
        body = res.json()
        assert res.status_code == 200
        assert_valid("ActionList", body)
        assert body["assumed"] is False and len(body["items"]) == 1  # 내 가게 것만
        item = body["items"][0]
        assert item["text"] == "야외석 22시 정리" and item["due_time"] == "22:00" and item["level"] == "yellow" and item["done_at"] is None and item["zone_id"] == "SS-2"
        done = await c.post(f"/api/v1/actions/{item['id']}/done", headers={"X-Requested-With": "dalbit-web"})
        assert done.status_code == 200
        assert_valid("Action", done.json())
        assert done.json()["done_at"] is not None and done.json()["id"] == item["id"]
        again = await c.post(f"/api/v1/actions/{item['id']}/done")
        assert again.status_code == 409 and again.json()["code"] == "ALREADY_DONE"
        assert_valid("Error", again.json())
        # 목록에는 이행 시각이 보인다
        res2 = await c.get("/api/v1/actions", params={"date": DAY.isoformat()})
        assert res2.json()["items"][0]["done_at"] is not None
        # 다른 가게(SS-1)의 계정: 목록은 비고, 남의 할 일 이행은 403
        from app.core import auth

        async def other(request):  # noqa: ANN001, ANN202
            return principal("merchant", STORE_SS1)

        with pytest.MonkeyPatch.context() as mp2:  # 안쪽에서만 바꾸고 나가며 되돌린다
            mp2.setattr(auth, "authenticate", other)
            res3 = await c.get("/api/v1/actions", params={"date": DAY.isoformat()})
            assert res3.status_code == 200 and res3.json()["items"] == []
            forbid = await c.post(f"/api/v1/actions/{item['id']}/done")
            assert forbid.status_code == 403 and forbid.json()["code"] == "FORBIDDEN"
            missing = await c.post("/api/v1/actions/00000000-0000-4000-8000-000000000000/done")
            assert missing.status_code == 404
        bad = await c.post("/api/v1/actions/not-a-uuid/done")
        assert bad.status_code == 404  # 잘못된 번호는 없는 번호와 같은 404(core/errors.py 정책)


@needs_db
@pytest.mark.asyncio
async def test_empty_day_and_non_store_roles(monkeypatch):
    async with client_in_tx(monkeypatch, principal("merchant", STORE_SS2)) as (c, _):
        res = await c.get("/api/v1/actions", params={"date": "2099-05-05"})
        assert res.status_code == 200 and res.json() == {"date": "2099-05-05", "items": [], "assumed": False}
        assert_valid("ActionList", res.json())
    async with client_in_tx(monkeypatch, principal("duty")) as (c, _):  # 가게 없는 계정 → 내 가게가 없다
        res = await c.get("/api/v1/actions", params={"date": "2099-05-05"})
        assert res.status_code == 200 and res.json()["items"] == []
    async with client_in_tx(monkeypatch, principal("gu")) as (c, _):
        assert (await c.get("/api/v1/actions")).status_code == 403
        assert (await c.post("/api/v1/actions/00000000-0000-4000-8000-000000000000/done")).status_code == 403
    async with client_in_tx(monkeypatch) as (c, _):
        assert (await c.get("/api/v1/actions")).status_code == 401


@needs_db
@pytest.mark.asyncio
async def test_preview_is_assumed_and_stores_nothing(monkeypatch):
    async with client_in_tx(monkeypatch, principal("merchant", STORE_SS2)) as (c, conn):
        before = (await (await conn.execute("select count(*)::int as n from app.actions")).fetchone())["n"]
        res = await c.get("/api/v1/actions", params={"preview": "true", "date": "2099-06-06"})
        body = res.json()
        assert res.status_code == 200
        assert_valid("ActionList", body)
        assert body["assumed"] is True and [i["text"] for i in body["items"]] == ["야외석 22시 정리"]
        assert all(i["id"] is None and i["assumed"] is True and i["level"] == "yellow" and i["zone_id"] == "SS-2" for i in body["items"])
        after = (await (await conn.execute("select count(*)::int as n from app.actions")).fetchone())["n"]
        assert before == after  # 저장 0
        # 가게가 없는 계정의 미리 보기는 빈 목록(가정값 표시만)
    async with client_in_tx(monkeypatch, principal("ops")) as (c, _):
        res = await c.get("/api/v1/actions", params={"preview": "true"})
        assert res.status_code == 200 and res.json()["assumed"] is True and res.json()["items"] == []


@needs_db
@pytest.mark.asyncio
async def test_lazy_create_on_read_when_frozen_signal_exists(monkeypatch):
    """15시 신호는 저장됐는데 할 일이 아직 없으면(예약 작업이 멈췄을 때) 첫 조회가 만든다(한 번만)."""
    async with client_in_tx(monkeypatch, principal("merchant", STORE_SS2)) as (c, conn):
        await _seed(conn)
        await conn.execute("delete from app.actions where target_date = %s", (DAY,))
        res = await c.get("/api/v1/actions", params={"date": DAY.isoformat()})
        assert len(res.json()["items"]) == 1
        res = await c.get("/api/v1/actions", params={"date": DAY.isoformat()})
        assert len(res.json()["items"]) == 1
