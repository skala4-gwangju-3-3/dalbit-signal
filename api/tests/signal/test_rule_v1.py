"""신호 규칙 v1 단위 시험(순수 함수, DB 없음)."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from app.domain.signal import engine
from app.domain.signal import rule_v1 as r
from app.domain.signal.engine import KST, AreaInputs, SignalInputs, ZoneInfo

CFG = r.merged_cfg(None)
FRI = date(2026, 12, 18)  # 금요일 밤


def _area(fcst_lvl: str | None = "약간 붐빔", *, temp: float = 8.0, sky: str = "맑음", ptype: str = "없음", rain: int = 10, hour: int = 21) -> AreaInputs:
    t = engine.target_datetime(FRI, hour)
    a = AreaInputs(area_id="seongsu-cafe", area_name="성수카페거리")
    a.latest = {
        "fetched_at": datetime(2026, 12, 18, 14, 55, tzinfo=KST),
        "data_time": datetime(2026, 12, 18, 14, 30, tzinfo=KST),
        "source": "server",
        "fcst": [{"t": t.isoformat(timespec="minutes"), "lvl": fcst_lvl, "min": 1, "max": 2}] if fcst_lvl else [],
    }
    a.weather_snap = {
        "fetched_at": a.latest["fetched_at"],
        "data_time": a.latest["data_time"],
        "weather": {"time": None, "temp": temp, "precpt_type": ptype, "pcp_msg": "", "fcst24": [
            {"dt": t.isoformat(timespec="minutes"), "temp": temp, "rain_chance": rain, "precpt_type": ptype, "sky": sky}
        ]},
    }  # fmt: skip
    return a


ZONE = ZoneInfo("SS-2", "seongsu-cafe", "성수카페거리 2구역", "adjacent", 0.79, "V02Q1940744", 120, 1)
NOISE = {("V02Q1940744", FRI.isoweekday(), 21): (52.0, 6)}


def test_plan_example_reproduces_65_7():
    """계획의 계산 예: 인구 70, 주거 79, 소음 52dB→35, 날씨 1.0(비·눈 없음, 기온은 반영 안 함) → 65.7점(노랑)."""
    assert r.congest_to_score("약간 붐빔", CFG) == 70
    assert r.residential_score(0.79, "adjacent", 21, CFG) == pytest.approx(79.0)
    assert r.noise_score(52, CFG) == pytest.approx(35.0)
    assert r.weather_multiplier(8, "없음", 10, CFG)[0] == 1.0
    score, w = r.combine({"population": 70, "residential": 79.0, "noise": 35.0}, 1.0, CFG)
    assert score == 65.7
    assert w == {"population": 0.5, "residential": 0.3, "noise": 0.2}
    assert r.level_of(score, CFG) == "yellow"


def test_plan_example_through_engine_cell():
    cell = engine.compute_cell(ZONE, _area(), FRI, 21, CFG, NOISE)
    assert cell["score"] == 65.7 and cell["level"] == "yellow"
    assert cell["weather_multiplier"]["value"] == 1.0
    assert cell["forecast_basis"] == "forecast" and cell["noise_basis"] == "weekly_file"
    assert cell["components"]["population"]["score"] == 70
    assert cell["components"]["residential"]["score"] == 79.0
    assert cell["components"]["noise"]["score"] == 35.0
    assert cell["sensors_used"] == [{"id": "V02Q1940744", "distance_m": 120, "avg_db": 52.0}]
    assert cell["sensors_excluded"] == 1
    reason = cell["reason"]
    assert reason.startswith("금 21시 노랑(65.7점)") and "인구 '약간 붐빔' 예측" in reason
    assert "주택가 맞닿음" in reason and "소음 센서 1대 평균 52dB" in reason and "맑음 8℃" in reason
    assert len(reason) <= 160


def test_reason_weekday_after_midnight_is_calendar_day():
    """금요일 밤 2시는 달력으로 토요일 2시다. 이유 문장의 요일은 달력 요일(재심사 R2 N7)."""
    cell = engine.compute_cell(ZONE, _area(hour=2), FRI, 2, CFG, NOISE)
    assert cell["reason"].startswith("토 2시 ")
    cell = engine.compute_cell(ZONE, _area(hour=23), FRI, 23, CFG, NOISE)
    assert cell["reason"].startswith("금 23시 ")


def test_no_sensor_drops_noise_axis_and_reweights():
    z = ZoneInfo("SS-2", "seongsu-cafe", "x", "adjacent", 0.79, None, None, 0)
    cell = engine.compute_cell(z, _area(), FRI, 21, CFG, {})
    c = cell["components"]
    assert c["noise"]["score"] is None and c["noise"]["weight"] == 0 and cell["noise_basis"] == "none" and cell["sensors_used"] == []
    assert c["population"]["weight"] == pytest.approx(0.625) and c["residential"]["weight"] == pytest.approx(0.375)
    assert sum(x["weight"] for x in c.values()) == pytest.approx(1.0)
    assert cell["score"] == r.round1((0.625 * 70 + 0.375 * 79.0) * 1.0)  # 73.4 (기온 반영 없음)
    assert "소음 센서 없음" in cell["reason"]


def test_missing_axis_when_no_ratio():
    z = ZoneInfo("SS-2", "seongsu-cafe", "x", "adjacent", None, "V02Q1940744", 1, 0)
    cell = engine.compute_cell(z, _area(), FRI, 21, CFG, NOISE)
    assert cell["components"]["residential"]["score"] is None
    assert sum(x["weight"] for x in cell["components"].values()) == pytest.approx(1.0)
    assert "주거 비율 자료 없음" in cell["reason"]


def test_deterministic_same_input_same_output():
    a = [engine.compute_cell(ZONE, _area(), FRI, 21, CFG, NOISE) for _ in range(3)]
    assert a[0] == a[1] == a[2]


@pytest.mark.parametrize(
    "temp,ptype,rain,expect",
    [
        (4.9, "없음", 0, 1.0),  # 기온은 점수에 반영하지 않는다
        (5.0, "없음", 0, 1.0),
        (9.9, "없음", 0, 1.0),
        (10.0, "없음", 0, 1.0),
        (-15, "없음", 0, 1.0),
        (20, "없음", 59, 1.0),
        (20, "없음", 60, 0.9),
        (20, "비", 0, 0.9),
        (-3, "눈", 0, 0.9),
        (3, "없음", 60, 0.9),
        (None, "없음", None, 1.0),
    ],
)
def test_weather_multiplier_boundaries(temp, ptype, rain, expect):
    assert r.weather_multiplier(temp, ptype, rain, CFG)[0] == expect


@pytest.mark.parametrize("score,lvl", [(0, "green"), (39.9, "green"), (40, "yellow"), (69.9, "yellow"), (70, "red"), (100, "red")])
def test_level_thresholds(score, lvl):
    assert r.level_of(score, CFG) == lvl


def test_level_uses_rounded_displayed_score():
    # 39.96 → 40.0으로 보이는 값이면 노랑이어야 화면과 어긋나지 않는다
    score, _ = r.combine({"population": 39.96, "residential": 39.96, "noise": 39.96}, 1.0, CFG)
    assert score == 40.0 and r.level_of(score, CFG) == "yellow"


def test_round1_half_up():
    assert r.round1(52.56) == 52.6 and r.round1(0.25) == 0.3 and r.round1(52.54) == 52.5


def test_late_hours_boost_and_cap():
    assert r.residential_score(0.79, "adjacent", 22, CFG) == pytest.approx(79.0)
    assert r.residential_score(0.79, "adjacent", 23, CFG) == pytest.approx(94.8)
    assert r.residential_score(0.79, "adjacent", 1, CFG) == pytest.approx(94.8)
    assert r.residential_score(1.2, "adjacent", 0, CFG) == 100.0  # 비율은 1까지, 1.2배 뒤 100 상한
    assert r.residential_score(0.5, "one_block", 21, CFG) == pytest.approx(30.0)
    assert r.residential_score(None, "adjacent", 21, CFG) is None


def test_noise_axis_edges():
    assert r.noise_score(45, CFG) == 0 and r.noise_score(30, CFG) == 0
    assert r.noise_score(65, CFG) == 100 and r.noise_score(80, CFG) == 100
    assert r.noise_score(55, CFG) == pytest.approx(50.0)


def test_population_fallback_order():
    # 1) 예측이 있으면 예측
    a = _area("보통")
    assert engine.population_axis(a, FRI, 21, CFG, r.WhatIf())["basis"] == "forecast"
    # 2) 예측이 없고 같은 요일(금) 관측이 있으면 평소 기준(중앙값)
    a = _area(None)
    a.history = {
        (date(2026, 12, 11), 21, "약간 붐빔"): 6,  # 지난 금요일 밤
        (date(2026, 12, 11), 22, "붐빔"): 6,
        (date(2026, 12, 12), 21, "여유"): 12,  # 토요일 밤(요일 다름)
    }
    p = engine.population_axis(a, FRI, 21, CFG, r.WhatIf())
    assert p["basis"] == "typical_weekday" and p["score"] == 70 and p["typical_days"] == 1 and p["label"] == "약간 붐빔"
    # 3) 같은 요일이 없으면 모든 밤의 같은 시각 중앙값
    a.history = {(date(2026, 12, 12), 21, "여유"): 12, (date(2026, 12, 13), 21, "보통"): 12, (date(2026, 12, 14), 21, "보통"): 12}
    p = engine.population_axis(a, FRI, 21, CFG, r.WhatIf())
    assert p["basis"] == "typical_all" and p["score"] == 40 and p["typical_days"] == 3 and p["label"] == "보통"
    # 4) 아무것도 없으면 none → 축 제외
    a.history = {}
    p = engine.population_axis(a, FRI, 21, CFG, r.WhatIf())
    assert p["basis"] == "none" and p["score"] is None
    cell = engine.compute_cell(ZONE, a, FRI, 21, CFG, NOISE)
    assert cell["components"]["population"]["score"] is None and cell["components"]["population"]["weight"] == 0
    assert "인구 자료 없음" in cell["reason"]


def test_night_hours_after_midnight_belong_to_previous_night():
    # 금요일 밤의 02시는 토요일 새벽 02:00에 해당
    assert engine.target_datetime(FRI, 2) == datetime(2026, 12, 19, 2, 0, tzinfo=KST)
    assert engine.target_datetime(FRI, 18) == datetime(2026, 12, 18, 18, 0, tzinfo=KST)
    assert engine.night_date(datetime(2026, 12, 19, 1, 30, tzinfo=KST)) == FRI
    assert engine.night_date(datetime(2026, 12, 18, 15, 0, tzinfo=KST)) == FRI
    assert engine.night_date(datetime(2026, 12, 19, 6, 0, tzinfo=KST)) == date(2026, 12, 19)
    # 자정 이후 시각의 예측은 다음 날 날짜의 예측 줄에서 찾는다
    a = _area("붐빔", hour=1)
    assert engine.population_axis(a, FRI, 1, CFG, r.WhatIf())["score"] == 100


def test_legacy_temp_keys_in_settings_are_ignored():
    # 운영 설정에 below10·below5가 남아 있어도 기온은 계수에 쓰지 않는다
    cfg = r.merged_cfg({"weather": {"precip": 0.9, "below10": 0.8, "below5": 0.5, "rain_chance_min": 60}})
    assert r.weather_multiplier(-10.0, "없음", 0, cfg) == (1.0, "비·눈 없음")
    assert r.weather_multiplier(3.0, "비", 0, cfg)[0] == 0.9
    assert "10℃ 미만" not in r.weather_multiplier(3.0, "없음", None, cfg)[1]
    assert r.DEFAULT_CFG["weather"] == {"precip": 0.9, "rain_chance_min": 60}


def test_what_if_overrides_inputs_only():
    base = engine.compute_cell(ZONE, _area("보통"), FRI, 21, CFG, NOISE)
    wi = engine.compute_cell(ZONE, _area("보통"), FRI, 21, CFG, NOISE, r.WhatIf(congest="붐빔", temp_c=18.0, precip=False))
    assert wi["components"]["population"]["score"] == 100 and wi["weather_multiplier"]["value"] == 1.0
    assert wi["score"] > base["score"] and wi["reason"].startswith("가정값 · ")
    rain = engine.compute_cell(ZONE, _area("보통"), FRI, 21, CFG, NOISE, r.WhatIf(precip=True))
    assert rain["weather_multiplier"]["value"] == 0.9
    # 비가 온다는 실제 예보도 '비 없음' 가정으로 덮을 수 있다
    wet = _area("보통", ptype="비", rain=90)
    dry = engine.compute_cell(ZONE, wet, FRI, 21, CFG, NOISE, r.WhatIf(precip=False))
    assert dry["weather_multiplier"]["value"] == 1.0  # 비 없음 가정이면 기온과 상관없이 1.0
    assert not r.WhatIf().active and r.WhatIf(temp_c=3).active


def test_board_cells_cover_all_zones_and_hours():
    zones = [ZONE, ZoneInfo("KD-1", "kondae", "건대 1구역", "apart", 0.794, None, None, 0)]
    inp = SignalInputs(cfg=CFG, areas={"seongsu-cafe": _area(), "kondae": AreaInputs("kondae", "건대입구역")}, zones=zones, noise=NOISE)
    cells = engine.compute_cells(inp, ["seongsu-cafe", "kondae"], FRI)
    assert len(cells) == 2 * 9
    assert [c["hour"] for c in cells[:9]] == [18, 19, 20, 21, 22, 23, 0, 1, 2]
    assert {c["zone_id"] for c in cells} == {"SS-2", "KD-1"}
    only = engine.compute_cells(inp, ["kondae"], FRI)
    assert len(only) == 9


def test_reason_is_capped_at_160():
    text = r.make_reason(
        weekday=4, hour=21, level="red", score=88.1, basis="typical_all", pop_label="약간 붐빔", typical_days=3, adjacency="adjacent",
        has_ratio=True, sensor_count=1, noise_db=60.0, weather_text="아주 긴 날씨 설명 " * 30, assumed=True,
    )  # fmt: skip
    assert len(text) <= 160 and text.endswith("…")


# ---- 18~02시 9칸(이슈 #22, 이전 #6의 12칸) ----------------------------------------------------------
def test_default_hours_are_nine_cells_18_to_02():
    assert CFG["hours"] == [18, 19, 20, 21, 22, 23, 0, 1, 2]


def test_hours_3_to_5_belong_to_previous_night_and_next_calendar_day():
    for h in (3, 4, 5):
        assert engine.target_datetime(FRI, h) == datetime(2026, 12, 19, h, 0, tzinfo=KST)
    assert engine.night_date(datetime(2026, 12, 19, 5, 59, tzinfo=KST)) == FRI  # 05시는 전날 밤
    assert engine.night_date(datetime(2026, 12, 19, 6, 0, tzinfo=KST)) == date(2026, 12, 19)  # 06시부터 다음 밤
    cell = engine.compute_cell(ZONE, _area("보통", hour=4), FRI, 4, CFG, NOISE)
    assert cell["reason"].startswith("토 4시 ")  # 금요일 밤의 04시는 토요일 새벽


def test_late_boost_covers_small_hours_and_stops_at_noon_cells():
    for h in (23, 0, 3, 5):
        assert r.residential_score(0.5, "adjacent", h, CFG) == pytest.approx(60.0)
    assert r.residential_score(0.5, "adjacent", 22, CFG) == pytest.approx(50.0)


def test_cell_without_population_forecast_is_marked_none_not_green():
    a = _area(None)  # 인구 예측 줄 없음, 평소 기준도 없음
    cell = engine.compute_cell(ZONE, a, FRI, 4, CFG, NOISE)
    assert cell["forecast_basis"] == "none"


def test_public_summary_skips_cells_without_forecast_and_lists_all_night_hours():
    from app.domain.signal import board

    def c(h, basis, score=20.0):
        return {"zone_id": "SS-2", "hour": h, "level": "green", "score": score, "reason": f"{h}시", "forecast_basis": basis}

    cells = [c(h, "none" if h == 2 else "forecast") for h in CFG["hours"]]
    out = board.build_public(
        area_id="seongsu-cafe", area_name="성수카페거리", target_date=FRI, cfg=CFG, fetched_at=None, data_time=None,
        freshness="fresh", cells=cells, now_hour=4,
    )  # fmt: skip
    assert out["night_hours"] == [18, 19, 20, 21, 22, 23, 0, 1, 2]
    assert [h["hour"] for h in out["hours"]] == [18, 19, 20, 21, 22, 23, 0, 1]  # 예측 없는 칸은 거짓 초록 대신 빠진다
    assert out["reason"] == "1시"  # 지금(04시)도 02시도 칸이 없으면 앞선 가장 가까운 칸


def test_pick_now_hour_over_nine_cells():
    from app.domain.signal.board import pick_now_hour

    full = CFG["hours"]
    assert [pick_now_hour(h, full) for h in (18, 23, 0, 2)] == [18, 23, 0, 2]
    assert [pick_now_hour(h, full) for h in (3, 4, 5)] == [2, 2, 2]  # 03~05시는 마지막 칸(02시)이 기준값이고, 화면은 '지금'으로 강조하지 않는다
    assert pick_now_hour(6, full) == 18 and pick_now_hour(12, full) == 18 and pick_now_hour(17, full) == 18
    assert pick_now_hour(5, [18, 19, 0, 1]) == 1
