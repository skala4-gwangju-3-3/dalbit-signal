"""GET /api/v1/areas: 계약 스키마, 역할별 qr_token, 캐시 헤더."""
from __future__ import annotations

import pytest
from _dbenv import client_in_tx, needs_db, principal
from _schema import assert_valid


@needs_db
@pytest.mark.asyncio
async def test_areas_ops_sees_qr_tokens_and_schema(monkeypatch):
    async with client_in_tx(monkeypatch, principal("ops")) as (c, _):
        res = await c.get("/api/v1/areas")
        assert res.status_code == 200 and res.headers["cache-control"] == "private, max-age=30"
        body = res.json()
        assert_valid("AreaList", body)
        areas = {a["id"]: a for a in body["areas"]}
        assert set(areas) == {"seongsu-cafe", "kondae"}
        ss = areas["seongsu-cafe"]
        assert ss["poi_code"] == "POI068" and ss["geom"]["type"] in ("Polygon", "MultiPolygon") and 37 < ss["center"]["lat"] < 38
        assert [z["id"] for z in ss["zones"]] == ["SS-1", "SS-2", "SS-3", "SS-4"] and all(z["qr_token"] for z in ss["zones"])
        assert len(ss["stores"]) == 12 and all(s["zone_id"].startswith("SS-") and "position" in s for s in ss["stores"])
        assert any(s["id"] == "V02Q1940744" for s in ss["sensors"])  # 영역 안 센서
        assert isinstance(ss["open_restaurants"], int) and ss["open_restaurants"] >= 0
        assert all(isinstance(z["open_restaurants"], int) for z in ss["zones"])
        assert sum(z["open_restaurants"] for z in ss["zones"]) <= ss["open_restaurants"] + 1  # 구역 합은 상권 합을 넘지 않는다(경계 중복 허용 1)


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["merchant", "duty", "gu"])
async def test_areas_hide_qr_token_from_non_ops(monkeypatch, role):
    async with client_in_tx(monkeypatch, principal(role)) as (c, _):
        res = await c.get("/api/v1/areas")
        assert res.status_code == 200
        assert_valid("AreaList", res.json())
        assert all(z["qr_token"] is None for a in res.json()["areas"] for z in a["zones"])
        assert "qr_token" not in res.text.replace('"qr_token":null', "")  # 값이 새지 않는다


@needs_db
@pytest.mark.asyncio
async def test_areas_requires_login(monkeypatch):
    async with client_in_tx(monkeypatch) as (c, _):
        res = await c.get("/api/v1/areas")
        assert res.status_code == 401
