"""S4: 서울시 실시간(citydata) 날씨가 없거나 오래되면 기상청 단기예보로 대체하고, 어느 쪽을 썼는지 근거에 남긴다."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from _dbenv import needs_db, rollback_conn

from app.domain.signal import engine, inputs
from app.domain.signal import rule_v1 as r
from app.domain.signal.engine import KST, AreaInputs, ZoneInfo

CFG = r.merged_cfg(None)
FRI = date(2026, 12, 18)
HOUR = 21
T = engine.target_datetime(FRI, HOUR)
NOW = datetime(2026, 12, 18, 21, 0, tzinfo=KST)
ZONE = ZoneInfo("SS-2", "seongsu-cafe", "성수카페거리 2구역", "adjacent", 0.79, None, None, 0)


def _citydata(temp: float, ptype: str, fetched: datetime) -> dict:
    return {
        "fetched_at": fetched,
        "data_time": fetched,
        "weather": {"time": None, "temp": temp, "precpt_type": ptype, "pcp_msg": "", "fcst24": [
            {"dt": T.isoformat(timespec="minutes"), "temp": temp, "rain_chance": 10, "precpt_type": ptype, "sky": "맑음"}]},
    }  # fmt: skip


def _kma(temp: float = 3.0, pop: int = 20, pty: int = 0, sky: int = 1, at: datetime = T) -> dict:
    return {"fetched_at": NOW, "base_time": NOW, "rows": [{"dt": at.isoformat(timespec="minutes"), "temp": temp, "pop": pop, "pty": pty, "sky": sky}]}


def _area(snap: dict | None, stale: bool, kma: dict | None) -> AreaInputs:
    a = AreaInputs(area_id="seongsu-cafe", area_name="성수카페거리")
    a.weather_snap, a.weather_stale, a.kma_forecast = snap, stale, kma
    return a


def _wx(a: AreaInputs) -> dict:
    return engine.weather_axis(a, FRI, HOUR, CFG, r.WhatIf())


def test_fresh_citydata_wins_and_is_labeled():
    wx = _wx(_area(_citydata(12.0, "없음", NOW), False, _kma(pty=1)))
    assert wx["source"] == "서울시 실시간" and wx["value"] == 1.0 and wx["input"].endswith("· 서울시 실시간")


def test_stale_citydata_is_replaced_by_kma_for_the_hour():
    wx = _wx(_area(_citydata(12.0, "없음", NOW - timedelta(hours=3)), True, _kma(temp=3.0, pty=1, sky=4)))
    assert wx["source"] == "기상청 단기예보" and wx["value"] == 0.3  # 비
    assert "기상청 단기예보" in wx["input"] and "비 3℃" in wx["input"]


def test_missing_citydata_uses_kma_temperature_and_rain_chance():
    cold = _wx(_area(None, True, _kma(temp=3.0, pop=20)))
    assert (cold["source"], cold["value"]) == ("기상청 단기예보", 0.5) and cold["text"] == "맑음 3℃"
    chance = _wx(_area(None, True, _kma(temp=15.0, pop=70)))
    assert chance["value"] == 0.3 and "강수확률 70%" in chance["input"]
    for pty, name in ((2, "비/눈"), (3, "눈"), (4, "소나기")):
        assert _wx(_area(None, True, _kma(pty=pty)))["text"].startswith(name)


def test_stale_citydata_kept_when_kma_has_no_row_for_that_hour():
    far = T + timedelta(hours=5)
    wx = _wx(_area(_citydata(8.0, "없음", NOW - timedelta(hours=3)), True, _kma(at=far)))
    assert wx["source"] == "서울시 실시간" and wx["value"] == 0.8


def test_no_weather_at_all_has_no_source_label():
    wx = _wx(_area(None, True, None))
    assert wx["source"] is None and wx["value"] == 1.0 and wx["input"] == "날씨 자료 없음"


def test_what_if_override_still_applies_to_kma_values():
    wi = r.WhatIf(precip=True)
    wx = engine.weather_axis(_area(None, True, _kma(temp=15.0)), FRI, HOUR, CFG, wi)
    assert wx["value"] == 0.3 and "(가정값)" in wx["input"] and wx["input"].endswith("· 기상청 단기예보")


def test_cell_basis_in_contract_field_and_same_input_same_output():
    a = _area(_citydata(12.0, "없음", NOW - timedelta(hours=3)), True, _kma(temp=3.0, pty=0))
    one = engine.compute_cell(ZONE, a, FRI, HOUR, CFG, {})
    two = engine.compute_cell(ZONE, a, FRI, HOUR, CFG, {})
    assert one == two
    assert one["weather_multiplier"]["value"] == 0.5 and one["weather_multiplier"]["input"].endswith("· 기상청 단기예보")


@needs_db
@pytest.mark.asyncio
async def test_load_inputs_reads_latest_kma_and_marks_old_citydata_stale():
    future = datetime(2099, 1, 2, 3, 0, tzinfo=KST)
    async with rollback_conn() as conn:
        await conn.execute(
            "insert into app.weather_forecasts (fetched_at, base_time, nx, ny, rows, source) values (%s, %s, 61, 126, %s::jsonb, 'server')",
            (future, future, '[{"dt":"2099-01-02T21:00+09:00","temp":-3.0,"pop":10,"pty":0,"sky":1}]'),
        )
        ids = ["seongsu-cafe", "kondae"]
        later = await inputs.load_inputs(conn, ids, CFG, now=future + timedelta(days=1))  # 어떤 스냅샷이든 45분을 넘음
        now_ = await inputs.load_inputs(conn, ids, CFG, now=datetime(2000, 1, 1, tzinfo=KST))  # 스냅샷이 '미래'라 신선
        for a in later.areas.values():
            assert a.kma_forecast is not None and a.kma_forecast["base_time"] == future and a.kma_forecast["rows"][0]["temp"] == -3.0
            assert a.weather_stale is True
        assert all(a.weather_stale is False for a in now_.areas.values() if a.weather_snap and a.weather_snap["weather"])
        target = date(2099, 1, 2)
        cells = engine.compute_cells(later, ids, target)
        assert any(c["weather_multiplier"]["input"].endswith("기상청 단기예보") for c in cells if c["hour"] == 21)
