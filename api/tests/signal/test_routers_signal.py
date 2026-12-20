"""신호 라우터: 응답이 계약 스키마(openapi.yaml)와 같은지, 캐시 헤더, 권한, 가정값 저장 0, 15시 고정 읽기, 예보 대 실제."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from _dbenv import client_in_tx, needs_data, needs_db, principal
from _schema import assert_valid

from app.core.areas import _env_switch
from app.domain.signal import engine, inputs, store
from app.domain.signal import rule_v1 as r

PUBLIC = "public, max-age=30, s-maxage=60, stale-while-revalidate=300"
DAY = date(2099, 1, 2)
ALL = ["seongsu-cafe", "kondae"]


async def _freeze_sample(conn, day=DAY):  # noqa: ANN001, ANN202
    cfg = r.merged_cfg(None)
    inp = await inputs.load_inputs(conn, ALL, cfg)
    cells = engine.compute_cells(inp, ALL, day, r.WhatIf(congest="약간 붐빔"))
    return await store.freeze_daily15(conn, cells, day, ALL)


@needs_db
@needs_data
@pytest.mark.asyncio
async def test_public_signal_schema_headers_and_404(monkeypatch):
    async with client_in_tx(monkeypatch) as (c, _):
        for area in ALL:
            res = await c.get("/api/v1/public/signal", params={"area": area})
            assert res.status_code == 200 and res.headers["cache-control"] == PUBLIC
            body = res.json()
            assert_valid("PublicSignal", body)
            assert body["area_id"] == area and body["run"] == "live" and len(body["night_hours"]) == 9
            got = [h["hour"] for h in body["hours"]]  # 서울시 인구 예측이 닿지 않은 칸은 비어 있을 수 있다
            assert got == [h for h in body["night_hours"] if h in got] and len(got) >= 7
        res = await c.get("/api/v1/public/signal", params={"area": "nowhere"})
        assert res.status_code == 404 and res.json()["code"] == "NOT_FOUND"
        assert_valid("Error", res.json())


@needs_db
@pytest.mark.asyncio
async def test_board_requires_staff_and_checks_roles(monkeypatch):
    async with client_in_tx(monkeypatch) as (c, _):  # 인증 주입 없음
        res = await c.get("/api/v1/signals", params={"area": "seongsu-cafe"})
        assert res.status_code == 401 and res.json()["code"] == "UNAUTHENTICATED"
    async with client_in_tx(monkeypatch, principal("merchant")) as (c, _):
        res = await c.get("/api/v1/signals", params={"area": "seongsu-cafe"})
        assert res.status_code == 200 and res.headers["cache-control"] == "private, max-age=30"
        assert_valid("SignalBoard", res.json())


@needs_db
@pytest.mark.asyncio
async def test_board_live_computed_schema(monkeypatch):
    async with client_in_tx(monkeypatch, principal("duty")) as (c, conn):
        q = "select count(*)::int as n, coalesce(max(computed_at)::text, '') as m from app.signals where area_id = 'seongsu-cafe'"
        before = await (await conn.execute(q)).fetchone()
        res = await c.get("/api/v1/signals", params={"area": "seongsu-cafe", "run": "live"})
        body = res.json()
        assert res.status_code == 200
        assert_valid("SignalBoard", body)
        assert body["assumed"] is False and body["what_if"] is None and body["run"] == "live"
        assert [z["id"] for z in body["zones"]] == ["SS-1", "SS-2", "SS-3", "SS-4"] and len(body["cells"]) in (28, 36)  # 예측 없는 칸은 뺀다
        assert body["weights"] == {"population": 0.5, "residential": 0.3, "noise": 0.2} and body["thresholds"] == {"yellow": 40, "red": 70}
        assert body["freshness"] in ("fresh", "stale", "replay", "missing")
        for cell in body["cells"]:
            assert abs(sum(v["weight"] for v in cell["components"].values()) - 1.0) < 1e-3 or all(v["score"] is None for v in cell["components"].values())
        # 읽기만 했다: 이 요청이 signals에 쓰지 않았다(행 수·최신 계산 시각 그대로)
        assert await (await conn.execute(q)).fetchone() == before


@needs_db
@needs_data
@pytest.mark.asyncio
async def test_what_if_marks_assumed_and_stores_nothing(monkeypatch):
    async with client_in_tx(monkeypatch, principal("ops")) as (c, conn):
        before = (await (await conn.execute("select count(*)::int as n from app.signals")).fetchone())["n"]
        res = await c.get("/api/v1/signals", params={"area": "kondae", "wi_congest": "붐빔", "wi_temp_c": "18", "wi_precip": "false"})
        body = res.json()
        assert res.status_code == 200
        assert_valid("SignalBoard", body)
        assert body["assumed"] is True and body["what_if"] == {"congest": "붐빔", "temp_c": 18.0, "precip": False} and body["run"] == "live"
        assert all(c_["reason"].startswith("가정값 · ") for c_ in body["cells"])
        assert all(c_["components"]["population"]["score"] == 100 and c_["weather_multiplier"]["value"] == 1.0 for c_ in body["cells"])
        # 일부 값만 줘도 assumed
        res2 = await c.get("/api/v1/signals", params={"area": "kondae", "wi_precip": "true"})
        assert res2.json()["assumed"] is True and res2.json()["what_if"] == {"congest": None, "temp_c": None, "precip": True}
        assert all(c_["weather_multiplier"]["value"] == 0.9 for c_ in res2.json()["cells"])
        after = (await (await conn.execute("select count(*)::int as n from app.signals")).fetchone())["n"]
        assert before == after  # 저장 0


@needs_db
@pytest.mark.asyncio
async def test_board_validation_errors(monkeypatch):
    async with client_in_tx(monkeypatch, principal("gu")) as (c, _):
        for params in ({"area": "kondae", "wi_congest": "아주붐빔"}, {"area": "kondae", "wi_temp_c": "99"}, {"area": "kondae", "run": "weekly"}, {"area": "x"}, {}):
            res = await c.get("/api/v1/signals", params=params)
            assert res.status_code == 422 and res.json()["code"] == "VALIDATION_FAILED"
            assert_valid("Error", res.json())


@needs_db
@pytest.mark.asyncio
async def test_board_reads_frozen_daily_15_exactly(monkeypatch):
    async with client_in_tx(monkeypatch, principal("merchant")) as (c, conn):
        assert await _freeze_sample(conn) == (72, False)
        res = await c.get("/api/v1/signals", params={"area": "seongsu-cafe", "run": "daily_15", "date": DAY.isoformat()})
        body = res.json()
        assert res.status_code == 200 and body["run"] == "daily_15" and body["date"] == "2099-01-02" and body["assumed"] is False
        assert_valid("SignalBoard", body)
        assert len(body["cells"]) == 36 and all(c_["components"]["population"]["input"] == "'약간 붐빔'(가정값)" for c_ in body["cells"])
        # 같은 날 live는 저장분이 없으면 (오늘 이후 날짜) 읽을 때 계산한다. daily_15 읽기는 항상 저장분 그대로
        res2 = await c.get("/api/v1/signals", params={"area": "seongsu-cafe", "run": "daily_15", "date": "2099-02-02"})
        assert res2.status_code == 200 and res2.json()["cells"] == []
        assert_valid("SignalBoard", res2.json())


@needs_db
@pytest.mark.asyncio
async def test_compare_counts_match_the_table(monkeypatch):
    async with client_in_tx(monkeypatch, principal("merchant")) as (c, conn):
        # 15시 고정 예보(전 시간 '약간 붐빔' 가정으로 저장) + 실제 수집분: 21시 약간 붐빔, 22시 붐빔, 23시 약간 붐빔(21분 뒤라도 ±15분 밖은 제외)
        await _freeze_sample(conn)
        for hh, mm, lvl in ((21, 0, "약간 붐빔"), (22, 5, "붐빔"), (23, 20, "약간 붐빔")):
            await conn.execute(
                "insert into app.city_snapshots (area_id, kind, fetched_at, data_time, congest_lvl, fcst, source) values "
                "('seongsu-cafe', 'ppltn', now(), %s, %s, '[]', 'replay')",
                (datetime(2099, 1, 2, hh, mm, tzinfo=engine.KST), lvl),
            )
        res = await c.get("/api/v1/signals/compare", params={"area": "seongsu-cafe", "date": DAY.isoformat()})
        body = res.json()
        assert res.status_code == 200
        assert_valid("SignalCompare", body)
        by = {row["hour"]: row for row in body["rows"]}
        assert len(body["rows"]) == 9 and body["forecast_computed_at"] is not None
        assert by[21]["match"] is True and by[22]["match"] is False and by[23]["match"] is None  # 23시는 20분 차이라 실제 자료 없음
        assert by[22]["forecast_congest"] == "약간 붐빔" and by[22]["actual_congest"] == "붐빔" and by[23]["actual_congest"] is None
        assert (body["matched"], body["total"]) == (1, 2) == (sum(1 for x in body["rows"] if x["match"] is True), sum(1 for x in body["rows"] if x["match"] is not None))
        # 고정 예보가 없는 날: 빈 표
        res2 = await c.get("/api/v1/signals/compare", params={"area": "kondae", "date": "2099-03-03"})
        assert_valid("SignalCompare", res2.json())
        assert res2.json()["rows"] == [] and res2.json()["forecast_computed_at"] is None and res2.json()["total"] == 0


@needs_db
@pytest.mark.asyncio
async def test_internal_recompute_requires_secret_and_rejects_bad_body(monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_SECRET", "test-secret-xyz")
    async with client_in_tx(monkeypatch) as (c, _):
        res = await c.post("/api/internal/signals/recompute", json={"run": "live"})
        assert res.status_code == 401
        h = {"X-Internal-Secret": "test-secret-xyz"}
        bad = await c.post("/api/internal/signals/recompute", json={"run": "weekly"}, headers=h)
        assert bad.status_code == 422
        extra = await c.post("/api/internal/signals/recompute", json={"run": "live", "foo": 1}, headers=h)
        assert extra.status_code == 422
        past = await c.post("/api/internal/signals/recompute", json={"run": "daily_15", "date": "2020-01-01"}, headers=h)
        assert past.status_code == 409 and past.json()["code"] == "CONFLICT_STATE"  # 오늘 밤 것만 고정 가능(실제 DB 쓰기 없음)


@needs_db
@pytest.mark.asyncio
async def test_internal_recompute_live_writes_rolled_back_and_idempotent(monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_SECRET", "test-secret-xyz")
    h = {"X-Internal-Secret": "test-secret-xyz"}
    async with client_in_tx(monkeypatch) as (c, conn):
        res = await c.post("/api/internal/signals/recompute", json={"run": "live", "date": "2099-01-02", "areas": ["seongsu-cafe"]}, headers=h)
        assert res.status_code == 200
        body = res.json()
        assert_valid("RecomputeResult", body)
        assert (body["run"], body["cells_written"], body["already_frozen"]) == ("live", 36, False)
        again = await c.post("/api/internal/signals/recompute", json={"run": "live", "date": "2099-01-02"}, headers=h)
        assert again.json()["cells_written"] == (234 if _env_switch() is True else 180)  # 끔: 구역 20(5곳) × 9시간, 켬: 구역 26 × 9시간
        n = (await (await conn.execute("select count(*)::int as n from app.signals where run = 'live' and target_date = '2099-01-02'")).fetchone())["n"]
        assert n == (234 if _env_switch() is True else 180)  # 덮어쓰기
        # 15시 고정 호출은 오늘 밤 날짜가 필요하다 → 서비스 함수로 롤백 연결에 직접 시험
        from app.core import db
        from app.domain.signal import service

        assert db.tx.__name__ == "fake_tx"  # 실제 DB에 15시 고정 행을 쓰지 않도록 롤백 연결로 바뀐 것을 확인
        now = datetime(2099, 1, 2, 15, 0, tzinfo=engine.KST)  # 먼 미래의 밤(실제 예보와 겹치지 않는다)
        first = await service.recompute("daily_15", None, ["kondae"], now=now)
        second = await service.recompute("daily_15", None, ["kondae"], now=now)
        assert_valid("RecomputeResult", first)
        assert_valid("RecomputeResult", second)
        assert (first["cells_written"], first["already_frozen"]) == (36, False)
        assert (second["cells_written"], second["already_frozen"]) == (0, True)
