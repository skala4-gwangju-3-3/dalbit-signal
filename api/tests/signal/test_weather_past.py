"""이미 지난 시각 칸(계산 시각보다 앞선 칸)은 지금 기온이 아니라 그 시각 자료를 쓴다."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from app.domain.signal import engine
from app.domain.signal import rule_v1 as r
from app.domain.signal.engine import KST, AreaInputs

CFG = r.merged_cfg(None)
NIGHT = date(2026, 12, 18)
NOW = datetime(2026, 12, 19, 3, 12, tzinfo=KST)


def _now_snap(temp: float) -> dict:
    return {"fetched_at": NOW, "data_time": NOW, "weather": {"time": None, "temp": temp, "precpt_type": "없음", "pcp_msg": "", "fcst24": [
        {"dt": "2026-12-19T04:00+09:00", "temp": temp, "rain_chance": 10, "precpt_type": "없음", "sky": "흐림"}]}}  # fmt: skip


def _area(**kw) -> AreaInputs:
    a = AreaInputs(area_id="kondae", area_name="건대입구역")
    a.weather_snap, a.weather_stale, a.now = _now_snap(-1.3), False, NOW
    for k, v in kw.items():
        setattr(a, k, v)
    return a


def _wx(a: AreaInputs, hour: int) -> dict:
    return engine.weather_axis(a, NIGHT, hour, CFG, r.WhatIf())


def test_past_hour_uses_stored_snapshot_not_current_temp():
    t18 = engine.target_datetime(NIGHT, 18)
    a = _area(wx_past=[{"data_time": t18 - timedelta(minutes=10), "temp": 7.0, "precpt_type": "없음"}])
    wx = _wx(a, 18)
    assert "7℃" in wx["input"] and "-1.3" not in wx["input"] and wx["value"] == 1.0  # 기온은 점수에 영향 없음
    assert wx["source"] == engine.SRC_CITYDATA_PAST and wx["input"].endswith(engine.SRC_CITYDATA_PAST)


def test_past_hour_falls_back_to_older_kma_issue():
    t19 = engine.target_datetime(NIGHT, 19)
    a = _area(kma_past={t19: {"dt": t19.isoformat(), "temp": 11.0, "pop": 10, "pty": 0, "sky": 1}})
    wx = _wx(a, 19)
    assert wx["value"] == 1.0 and "11℃" in wx["input"] and wx["source"] == engine.SRC_KMA_PAST


def test_past_hour_without_record_says_current_temp_instead():
    wx = _wx(_area(), 20)
    assert "-1.3℃" in wx["input"] and wx["input"].endswith("지금 기온으로 대신") and wx["value"] == 1.0


def test_far_snapshot_is_not_used():
    t18 = engine.target_datetime(NIGHT, 18)
    wx = _wx(_area(wx_past=[{"data_time": t18 + timedelta(hours=2), "temp": 9.0, "precpt_type": "없음"}]), 18)
    assert wx["input"].endswith("지금 기온으로 대신")


def test_future_hour_unchanged_and_no_now_means_old_behavior():
    wx = _wx(_area(), 4)  # 04시 = 12/19 04:00, 아직 앞날 → 예보 그대로
    assert wx["source"] == engine.SRC_CITYDATA and "지금 기온" not in wx["input"]
    old = _wx(_area(now=None), 20)
    assert old["source"] == engine.SRC_CITYDATA and "대신" not in old["input"]
