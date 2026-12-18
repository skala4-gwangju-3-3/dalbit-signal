"""달빛야장 6곳(P22): 기능 스위치, 인구 빌려 쓰기(borrowed), 평소 패턴(pattern), 응답 세 필드, 근거 문장, 수집 대상.

DB 없이 도는 시험이다(가짜 연결·가짜 설정). 운영 DB·공공 API를 부르지 않는다.
"""
from __future__ import annotations

import asyncio
import re
import sys
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _schema import assert_valid  # noqa: E402

from app.core import areas as areas_mod  # noqa: E402
from app.core.areas import ALL_AREA_IDS, AREA_IDS, YAJANG_IDS, known, known_visible, visible_ids  # noqa: E402
from app.core.errors import ApiError  # noqa: E402
from app.domain.collect import service as collect_service  # noqa: E402
from app.domain.signal import board, compare, engine, inputs, pop, rule_v1  # noqa: E402
from app.domain.signal.engine import KST, AreaInputs, ZoneInfo  # noqa: E402

CFG = rule_v1.merged_cfg(None)
BASE = list(AREA_IDS)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clean_switch(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("YAJANG_AREAS", raising=False)
    areas_mod.reset_switch_cache()
    yield
    areas_mod.reset_switch_cache()


# ---------------------------------------------------------------- 기능 스위치
def test_switch_off_by_default_when_settings_unreadable(monkeypatch):
    from app.core import appsettings

    async def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("db down")

    monkeypatch.setattr(appsettings, "get", boom)
    assert run(visible_ids()) == BASE  # 못 읽으면 꺼짐


def test_switch_env_wins_over_settings(monkeypatch):
    from app.core import appsettings

    async def feats_on(key: str, default: Any = None) -> Any:
        return {"yajang": True}

    monkeypatch.setattr(appsettings, "get", feats_on)
    assert run(visible_ids()) == list(ALL_AREA_IDS)
    monkeypatch.setenv("YAJANG_AREAS", "0")  # 환경 변수가 먼저
    assert run(visible_ids()) == BASE
    monkeypatch.setenv("YAJANG_AREAS", "true")
    assert run(visible_ids()) == list(ALL_AREA_IDS)
    monkeypatch.setenv("YAJANG_AREAS", "아무거나")  # 알 수 없는 값은 꺼짐
    assert run(visible_ids()) == BASE


def test_switch_setting_cached_60s(monkeypatch):
    from app.core import appsettings

    calls = {"n": 0}
    state = {"on": True}

    async def feats(key: str, default: Any = None) -> Any:
        calls["n"] += 1
        return {"yajang": state["on"]}

    monkeypatch.setattr(appsettings, "get", feats)
    assert run(areas_mod.yajang_on()) is True
    state["on"] = False
    assert run(areas_mod.yajang_on()) is True and calls["n"] == 1  # 60초 안에는 다시 읽지 않는다
    areas_mod._switch["at"] = areas_mod._switch["at"] - 61  # type: ignore[operator]
    assert run(areas_mod.yajang_on()) is False and calls["n"] == 2
    assert areas_mod.SWITCH_TTL_S == 60


def test_switch_setting_must_be_true_not_truthy(monkeypatch):
    from app.core import appsettings

    async def feats(key: str, default: Any = None) -> Any:
        return {"yajang": "false"}  # 문자열은 켜짐으로 보지 않는다

    monkeypatch.setattr(appsettings, "get", feats)
    assert run(areas_mod.yajang_on()) is False


def test_known_off_equals_old_behaviour_and_on_adds_six(monkeypatch):
    assert known(None) == BASE and known([]) == BASE and known(["nope"]) == BASE
    assert known(["kondae", "seongsu-cafe"]) == ["seongsu-cafe", "kondae"]
    assert known(["yj-serosu", "kondae"]) == ["kondae"]  # 꺼짐: 새 6곳은 걸러진다
    assert run(known_visible(["yj-serosu", "kondae"])) == ["kondae"]
    monkeypatch.setenv("YAJANG_AREAS", "1")
    assert run(known_visible(["yj-serosu", "kondae"])) == ["kondae", "yj-serosu"]
    assert run(known_visible(None)) == list(ALL_AREA_IDS)


def test_ensure_visible_404_when_off(monkeypatch):
    with pytest.raises(ApiError) as e:
        run(areas_mod.ensure_visible("yj-sangbong"))
    assert e.value.status == 404 and e.value.code == "NOT_FOUND"
    run(areas_mod.ensure_visible("kondae"))  # 기존 5곳은 항상 통과
    monkeypatch.setenv("YAJANG_AREAS", "1")
    run(areas_mod.ensure_visible("yj-sangbong"))


def test_ids_and_contract_enum_agree():
    import yaml

    spec = yaml.safe_load((Path(__file__).resolve().parents[3] / "contracts" / "openapi.yaml").read_text(encoding="utf-8"))
    sch = spec["components"]["schemas"]
    assert tuple(sch["AreaId"]["enum"]) == ALL_AREA_IDS
    assert ALL_AREA_IDS[:5] == AREA_IDS and ALL_AREA_IDS[5:] == YAJANG_IDS
    zre, cre = re.compile(sch["ZoneId"]["pattern"]), re.compile(sch["PublicCode"]["pattern"])
    for pre in ("KM", "SO", "SM", "SR", "CS", "SB"):
        assert zre.match(f"{pre}-1") and cre.match(f"{pre}1-K7QM")
    from app.routers.public_reports import CODE_RE

    assert CODE_RE.match("SB1-K7QM") and CODE_RE.match("SS2-K7QM") and not CODE_RE.match("XX1-K7QM")
    assert set(sch["PopMode"]["enum"]) == set(pop.MODES)


# ---------------------------------------------------------------- 가짜 연결
class FakeCur:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def fetchall(self) -> list[dict[str, Any]]:
        return self.rows

    async def fetchone(self) -> dict[str, Any] | None:
        return self.rows[0] if self.rows else None


class FakeConn:
    """SQL 문장 속 낱말로 답을 고른다. 부른 문장과 인자를 그대로 남긴다."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.log: list[tuple[str, Any]] = []

    async def execute(self, sql: str, params: Any = None) -> FakeCur:
        self.log.append((sql, params))
        for key, rows in self.answers.items():
            if key in sql:
                return FakeCur(rows)
        return FakeCur([])


NOW = datetime(2026, 12, 18, 21, 0, tzinfo=KST)
Z_KM = {"zone_id": "KM-1", "area_id": "yj-kondae-mat", "name": "골목", "area_name": "건대 맛의거리", "adjacency": "adjacent", "lat": 37.54, "lng": 127.07,
        "ratio": 0.8, "sensor_id": None, "distance_m": None, "sensors_excluded": 0}
Z_SB = {**Z_KM, "zone_id": "SB-1", "area_id": "yj-sangbong", "area_name": "상봉 먹자골목"}
Z_KD = {**Z_KM, "zone_id": "KD-1", "area_id": "kondae", "area_name": "건대입구역"}


def snap(area: str, kind: str = "ppltn", lvl: str = "보통") -> dict[str, Any]:
    fc = [{"t": "2026-12-18 22:00", "lvl": "붐빔"}] if kind == "ppltn" else []
    return {"area_id": area, "kind": kind, "fetched_at": NOW, "data_time": NOW, "congest_lvl": lvl, "fcst": fc, "weather": {"temp": 12} if kind == "citydata" else None, "source": "server"}


def answers(zones: list[dict[str, Any]], pops: list[dict[str, Any]], extra: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, list[dict[str, Any]]]:
    base = {
        "from app.zones z": zones,
        "from app.areas a left join app.areas s": pops,
        "distinct on (area_id, kind)": [snap("kondae"), snap("kondae", "citydata")],
        "from app.weather_forecasts": [],
        "from app.city_snapshots": [],
        "from app.collector_state": [{"area_id": "kondae", "last_fetched_at": NOW, "fail_streak": 0}],
        "from app.sdot_hourly": [],
    }
    base.update(extra or {})
    return base


def load(conn: FakeConn, ids: list[str]) -> Any:
    return run(inputs.load_inputs(conn, ids, CFG, NOW))  # type: ignore[arg-type]


# ---------------------------------------------------------------- 기존 5곳은 그대로
def test_base_area_reads_own_rows_and_never_touches_pop_columns():
    conn = FakeConn(answers([Z_KD], []))
    inp = load(conn, ["kondae"])
    a = inp.areas["kondae"]
    assert (a.pop_mode, a.pop_source_name) == ("live", None)
    assert a.latest is not None and a.latest["lvl"] == "보통" and a.weather_snap is not None
    assert a.last_fetched_at == NOW
    sqls = " ".join(s for s, _ in conn.log)
    assert "pop_mode" not in sqls and "pop_source_area_id" not in sqls and "area_pop_pattern" not in sqls  # 아직 열이 없는 DB에서도 같은 질의
    latest = next(p for s, p in conn.log if "distinct on (area_id, kind)" in s)
    assert latest["areas"] == ["kondae"]


def test_base_cells_identical_with_and_without_pop_fields():
    a1 = AreaInputs(area_id="kondae", area_name="건대입구역", latest={"fetched_at": NOW, "data_time": NOW, "source": "server", "fcst": [], "lvl": "보통"})
    a1.history[(date(2026, 12, 11), 22, "붐빔")] = 3
    a2 = AreaInputs(area_id="kondae", area_name="건대입구역", pop_mode="live", pop_source_name=None, latest=a1.latest)
    a2.history = dict(a1.history)
    z = ZoneInfo("KD-1", "kondae", "골목", "adjacent", 0.9)
    for h in CFG["hours"]:
        assert engine.compute_cell(z, a1, date(2026, 12, 18), h, CFG, {}) == engine.compute_cell(z, a2, date(2026, 12, 18), h, CFG, {})
    reason = engine.compute_cell(z, a1, date(2026, 12, 18), 22, CFG, {})["reason"]
    assert "값)" not in reason and "평소 패턴" not in reason  # 출처 문구가 새지 않는다


def test_make_reason_without_source_unchanged():
    kw: dict[str, Any] = dict(weekday=4, hour=22, level="yellow", score=55.5, basis="typical_weekday", pop_label="보통", typical_days=3, adjacency="adjacent",
                              has_ratio=True, sensor_count=0, noise_db=None, weather_text="맑음 12℃", assumed=False)
    assert rule_v1.make_reason(**kw) == "금 22시 노랑(55.5점) · 인구 '보통' 평소 기준 · 주택가 맞닿음 · 소음 센서 없음 · 맑음 12℃"


def test_live_pop_fields_default_in_responses():
    cfg = CFG
    cells = [{"zone_id": "KD-1", "hour": h, "level": "green", "score": 10.0, "reason": "x"} for h in cfg["hours"]]
    out = board.build_public(area_id="kondae", area_name="건대입구역", target_date=date(2026, 12, 18), cfg=cfg, fetched_at=NOW, data_time=NOW,
                             freshness="fresh", cells=cells, now_hour=22)
    assert (out["pop_mode"], out["pop_source_name"], out["pop_note"]) == ("live", None, None)
    assert_valid("PublicSignal", out)


# ---------------------------------------------------------------- 인구 빌려 쓰기
def test_borrowed_reads_source_area_and_adds_source_to_reason():
    pops = [{"id": "yj-kondae-mat", "pop_mode": "borrowed", "src_id": "kondae", "src_name": "건대입구역"}]
    conn = FakeConn(answers([Z_KM], pops))
    inp = load(conn, ["yj-kondae-mat"])
    a = inp.areas["yj-kondae-mat"]
    assert (a.pop_mode, a.pop_source_name) == ("borrowed", "건대입구역")
    assert a.latest is not None and a.latest["lvl"] == "보통" and a.weather_snap is not None and a.last_fetched_at == NOW  # 빌려 온 상권의 행
    latest = next(p for s, p in conn.log if "distinct on (area_id, kind)" in s)
    assert latest["areas"] == ["kondae"]  # 요청한 상권이 아니라 빌려 오는 상권 id로 조회
    cells = engine.compute_cells(inp, ["yj-kondae-mat"], date(2026, 12, 18))
    c22 = next(c for c in cells if c["hour"] == 22)
    assert "(건대입구역 값)" in c22["reason"] and "인구 '붐빔' 예측(건대입구역 값)" in c22["reason"]
    assert c22["components"]["population"]["input"] == "'붐빔' 예측(건대입구역 값)"
    assert len(c22["reason"]) <= 160
    assert c22["area_id"] == "yj-kondae-mat"  # 셀은 요청한 상권의 것


def test_borrowed_two_areas_same_source_and_base_values_untouched():
    pops = [
        {"id": "yj-sadang-orak", "pop_mode": "borrowed", "src_id": "sadang", "src_name": "사당역"},
        {"id": "yj-sadang1", "pop_mode": "borrowed", "src_id": "sadang", "src_name": "사당역"},
    ]
    z1 = {**Z_KM, "zone_id": "SO-1", "area_id": "yj-sadang-orak", "area_name": "사당오락"}
    z2 = {**Z_KM, "zone_id": "SM-1", "area_id": "yj-sadang1", "area_name": "사당1동"}
    conn = FakeConn(answers([z1, z2], pops, {"distinct on (area_id, kind)": [snap("sadang"), snap("sadang", "citydata")]}))
    inp = load(conn, ["yj-sadang-orak", "yj-sadang1"])
    assert inp.areas["yj-sadang-orak"].latest == inp.areas["yj-sadang1"].latest and inp.areas["yj-sadang1"].latest is not None
    latest = next(p for s, p in conn.log if "distinct on (area_id, kind)" in s)
    assert latest["areas"] == ["sadang"]  # 사당 두 곳은 같은 값, 질의는 한 번
    assert "사당역 값" in next(c for c in engine.compute_cells(inp, ["yj-sadang1"], date(2026, 12, 18)) if c["hour"] == 22)["reason"]


def test_pop_infos_base_no_query_and_fallbacks():
    conn = FakeConn({})
    out = run(pop.load_pop_infos(conn, BASE))  # type: ignore[arg-type]
    assert conn.log == [] and all(v.mode == "live" and v.source_id == k for k, v in out.items())
    conn = FakeConn({"from app.areas a": [
        {"id": "yj-serosu", "pop_mode": "borrowed", "src_id": None, "src_name": None},  # 빌려 올 곳이 비었다 → 거짓 값 대신 평소 패턴
        {"id": "yj-sangbong", "pop_mode": "pattern", "src_id": None, "src_name": None},
        {"id": "yj-changdong-st", "pop_mode": "weird", "src_id": None, "src_name": None},
    ]})
    out = run(pop.load_pop_infos(conn, ["yj-serosu", "yj-sangbong", "yj-changdong-st"]))  # type: ignore[arg-type]
    assert out["yj-serosu"].mode == "pattern" and out["yj-sangbong"].source_id is None and out["yj-changdong-st"].mode == "live"


def test_pop_fields_and_notes():
    live = pop.live_info("kondae").fields()
    assert live == {"pop_mode": "live", "pop_source_name": None, "pop_note": None}
    b = pop.PopInfo("borrowed", "kondae", "건대입구역").fields()
    assert b["pop_mode"] == "borrowed" and b["pop_source_name"] == "건대입구역"
    assert b["pop_note"] == "서울시는 골목 단위 실시간 인구를 주지 않아요. 가장 가까운 관측 장소 건대입구역의 값을 써요."
    p = pop.PopInfo("pattern").fields()
    assert p["pop_mode"] == "pattern" and p["pop_source_name"] is None
    assert p["pop_note"] == ("서울시 실시간 인구 121곳에 이 골목이 없고 가까운 유동인구 센서도 없어요. "
                            "그래서 11월 생활인구로 같은 요일·같은 시간의 평소 수준을 보여 드려요.")


def test_responses_validate_against_contract_for_borrowed_and_pattern():
    cells = [{"zone_id": "KM-1", "hour": h, "level": "green", "score": 10.0, "reason": "x"} for h in CFG["hours"]]
    for info in (pop.PopInfo("borrowed", "kondae", "건대입구역"), pop.PopInfo("pattern")):
        out = board.build_public(area_id="yj-kondae-mat", area_name="건대 맛의거리", target_date=date(2026, 12, 18), cfg=CFG, fetched_at=None,
                                 data_time=None, freshness="missing", cells=cells, now_hour=22, pop_fields=info.fields())
        assert_valid("PublicSignal", out)
        assert out["pop_mode"] == info.mode


# ---------------------------------------------------------------- 평소 패턴 (리드 결정 12/18 18:50: 신호 계산에 넣지 않는다)
def pattern_area() -> AreaInputs:
    return AreaInputs(area_id="yj-sangbong", area_name="상봉 먹자골목", pop_mode="pattern")


def test_pattern_axis_is_missing_so_weights_move_to_residential_and_noise():
    z = ZoneInfo("SB-1", "yj-sangbong", "골목", "adjacent", 0.9)
    c = engine.compute_cell(z, pattern_area(), date(2026, 12, 18), 22, CFG, {})
    pop_axis = c["components"]["population"]
    assert pop_axis["score"] is None and pop_axis["congest"] is None and c["forecast_basis"] == "none"
    assert "인구 자료 없음" in c["reason"] and "평소 패턴" not in c["reason"]
    assert pop_axis["weight"] == 0 and round(c["components"]["residential"]["weight"] + c["components"]["noise"]["weight"], 4) == 1.0
    assert c["fetched_at"] is None and c["data_time"] is None  # 실시간 수집이 없다
    # 기존 결측 경로와 같은 값: 인구 스냅샷이 아예 없는 live 상권과 점수가 같다
    live_missing = engine.compute_cell(z, AreaInputs(area_id="yj-sangbong", area_name="상봉 먹자골목"), date(2026, 12, 18), 22, CFG, {})
    assert (c["score"], c["level"]) == (live_missing["score"], live_missing["level"])


def test_pattern_what_if_congest_still_applies():
    z = ZoneInfo("SB-1", "yj-sangbong", "골목", "adjacent", 0.9)
    cw = engine.compute_cell(z, pattern_area(), date(2026, 12, 18), 22, CFG, {}, rule_v1.WhatIf(congest="붐빔"))
    assert cw["components"]["population"]["congest"] == "붐빔" and "(가정값)" in cw["reason"]


def test_pattern_load_inputs_has_no_pattern_query_and_no_snapshots():
    pops = [{"id": "yj-sangbong", "pop_mode": "pattern", "src_id": None, "src_name": None}]
    conn = FakeConn(answers([Z_SB], pops, {"distinct on (area_id, kind)": []}))
    inp = load(conn, ["yj-sangbong"])
    a = inp.areas["yj-sangbong"]
    assert a.pop_mode == "pattern" and a.latest is None and a.last_fetched_at is None
    assert not any("area_pop_pattern" in s for s, _ in conn.log)  # 패턴은 신호 계산 입력이 아니다
    snaps = [p for s, p in conn.log if "distinct on (area_id, kind)" in s]
    assert snaps and snaps[0]["areas"] == []  # 스냅샷을 읽을 상권이 없다


def test_pattern_note_adds_relative_level_sentence_only_for_validated_night_hours():
    base = "서울시 실시간 인구 121곳에 이 골목이 없고 가까운 유동인구 센서도 없어요. 그래서 11월 생활인구로 같은 요일·같은 시간의 평소 수준을 보여 드려요."
    assert pop.PopInfo("pattern").fields()["pop_note"] == base
    for lvl, phrase in (("여유", "한산한 편"), ("보통", "보통"), ("약간 붐빔", "붐비는 편"), ("붐빔", "붐비는 편")):
        assert pop.PopInfo("pattern").fields(lvl)["pop_note"] == base + f" 이 동네 안에서 이 시간대는 평소 {phrase}이에요."
    assert pop.PopInfo("pattern").fields("모름")["pop_note"] == base
    assert pop.PopInfo("borrowed", "kondae", "건대입구역").fields("붐빔")["pop_note"].startswith("서울시는 골목 단위") and "평소" not in pop.PopInfo("borrowed", "kondae", "건대입구역").fields("붐빔")["pop_note"]
    # 금요일 22시 = (dow 4, 22). 2026-12-18은 금요일. 새벽 1시는 달력 요일이라 토요일 = (5, 1)
    fri22 = datetime(2026, 12, 18, 22, 5, tzinfo=KST)
    conn = FakeConn({"from app.area_pop_pattern": [{"level": "붐빔"}]})
    assert run(pop.pattern_level_now(conn, "yj-sangbong", fri22)) == "붐빔"  # type: ignore[arg-type]
    assert conn.log[-1][1] == {"a": "yj-sangbong", "d": 4, "h": 22}
    sat01 = datetime(2026, 12, 19, 1, 5, tzinfo=KST)
    run(pop.pattern_level_now(conn, "yj-sangbong", sat01))  # type: ignore[arg-type]
    assert conn.log[-1][1] == {"a": "yj-sangbong", "d": 5, "h": 1}
    n = len(conn.log)
    for h in (3, 4, 5, 12, 17):  # 밤 검증 시각 밖에서는 DB도 묻지 않고 문장도 없다
        assert run(pop.pattern_level_now(conn, "yj-sangbong", datetime(2026, 12, 19, h, 0, tzinfo=KST))) is None  # type: ignore[arg-type]
    assert len(conn.log) == n
    assert run(pop.pattern_level_now(FakeConn({}), "yj-sangbong", fri22)) is None  # type: ignore[arg-type]  # 행이 없으면 지어내지 않는다
    live = run(pop.fields_now(FakeConn({}), "kondae", fri22))  # type: ignore[arg-type]
    assert live == {"pop_mode": "live", "pop_source_name": None, "pop_note": None}


def test_freshness_parts_and_compare_follow_source():
    pops = [{"id": "yj-kondae-mat", "pop_mode": "borrowed", "src_id": "kondae", "src_name": "건대입구역"}]
    conn = FakeConn({"from app.areas a left join app.areas s": pops, "from (select 1) x": [
        {"snap_fetched_at": NOW, "data_time": NOW, "source": "server", "last_fetched_at": None, "fail_streak": 0}]})
    parts = run(inputs.load_freshness_parts(conn, "yj-kondae-mat"))  # type: ignore[arg-type]
    assert parts["last_fetched_at"] == NOW and conn.log[-1][1] == {"a": "kondae"}
    conn = FakeConn({"from app.areas a left join app.areas s": [{"id": "yj-sangbong", "pop_mode": "pattern", "src_id": None, "src_name": None}]})
    parts = run(inputs.load_freshness_parts(conn, "yj-sangbong"))  # type: ignore[arg-type]
    assert parts == {"last_fetched_at": None, "data_time": None, "fail_streak": 0, "source": None}
    # 기존 5곳: 지금처럼 자기 상권으로 조회, 열을 읽지 않는다
    conn = FakeConn({"from (select 1) x": [{"snap_fetched_at": None, "data_time": None, "source": None, "last_fetched_at": None, "fail_streak": 0}]})
    run(inputs.load_freshness_parts(conn, "garosu"))  # type: ignore[arg-type]
    assert [p for _, p in conn.log] == [{"a": "garosu"}]


def test_compare_borrowed_matches_against_source_snapshots(monkeypatch):
    from app.domain.signal import store

    async def fake_read(conn: Any, area_id: str, d: date, run_: str) -> list[dict[str, Any]]:
        return [{"hour": 22, "components": {"population": {"congest": "보통"}}, "score": 50, "zone_id": "KM-1", "level": "yellow", "computed_at": NOW}]

    monkeypatch.setattr(store, "read_cells", fake_read)
    conn = FakeConn({"from app.areas a left join app.areas s": [{"id": "yj-kondae-mat", "pop_mode": "borrowed", "src_id": "kondae", "src_name": "건대입구역"}],
                     "from app.city_snapshots": [{"data_time": NOW + timedelta(hours=1), "congest_lvl": "보통"}]})
    out = run(compare.compare(conn, "yj-kondae-mat", date(2026, 12, 18), [22]))  # type: ignore[arg-type]
    q = next(p for s, p in conn.log if "city_snapshots" in s)
    assert q[0] == "kondae" and out["area_id"] == "yj-kondae-mat"
    conn = FakeConn({"from app.areas a left join app.areas s": [{"id": "yj-sangbong", "pop_mode": "pattern", "src_id": None, "src_name": None}]})
    out = run(compare.compare(conn, "yj-sangbong", date(2026, 12, 18), [22]))  # type: ignore[arg-type]
    assert not any("city_snapshots" in s for s, _ in conn.log) and out["total"] == 0


# ---------------------------------------------------------------- 수집
LIVE5 = [{"id": a, "place": f"장소-{a}", "lat": 37.5, "lng": 127.0 + i * 0.01} for i, a in enumerate(BASE)]
YJ6 = [{"id": a, "place": None, "lat": 37.55, "lng": 127.05 + i * 0.01} for i, a in enumerate(YAJANG_IDS)]


class TxConn:
    def __init__(self, rows_by_key: dict[str, list[dict[str, Any]]]) -> None:
        self.rows_by_key = rows_by_key
        self.log: list[tuple[str, Any]] = []

    async def execute(self, sql: str, params: Any = None) -> FakeCur:
        self.log.append((sql, params))
        if "from app.areas a" in sql:
            ids = params["ids"]
            return FakeCur([r for r in self.rows_by_key["areas"] if r["id"] in ids])
        if "collector_state" in sql and sql.startswith("select"):
            return FakeCur([])
        return FakeCur([])


def patch_db(monkeypatch: pytest.MonkeyPatch, conn: TxConn) -> None:
    @asynccontextmanager
    async def fake_tx(*a: Any, **k: Any):  # noqa: ANN202
        yield conn

    monkeypatch.setattr(collect_service.db, "tx", fake_tx)


def test_collect_reads_only_live_places_and_hides_new_six_when_off(monkeypatch):
    conn = TxConn({"areas": LIVE5 + YJ6})
    patch_db(monkeypatch, conn)
    areas, _states, grids = run(collect_service._read_state_grids())
    assert [a["id"] for a in areas] == BASE and [a["id"] for a in grids] == BASE
    assert next(p for s, p in conn.log if "from app.areas a" in s)["ids"] == BASE  # 꺼짐: 질의에 새 6곳이 아예 안 들어간다
    monkeypatch.setenv("YAJANG_AREAS", "1")
    areas, _states, grids = run(collect_service._read_state_grids())
    assert [a["id"] for a in areas] == BASE  # 켜도 서울시를 부를 상권은 자기 장소가 있는 5곳뿐
    assert [a["id"] for a in grids] == list(ALL_AREA_IDS)  # 기상청 격자는 보이는 상권 전체 기준


def test_collect_seoul_call_count_unchanged_with_switch_on(monkeypatch):
    from app.adapters import kma, seoul

    counts: dict[str, int] = {"fetch": 0}
    places: list[str] = []

    async def fake_fetch(kind: str, place: str, client: Any) -> Any:
        counts["fetch"] += 1
        places.append(f"{kind}:{place}")
        raise seoul.SeoulError("TEST")  # 응답 해석 없이 실패로 센다(공공 API는 부르지 않는다)

    monkeypatch.setattr(seoul, "fetch", fake_fetch)
    monkeypatch.setattr(kma, "service_key", lambda: None)  # 기상청 호출 없음
    monkeypatch.delenv("DATA_MODE", raising=False)

    def one_run() -> tuple[int, list[str]]:
        counts["fetch"] = 0
        places.clear()
        conn = TxConn({"areas": LIVE5 + YJ6})
        patch_db(monkeypatch, conn)
        res = run(collect_service.run(["ppltn", "citydata"], now=NOW, mode="live", client=object()))
        assert res["failed"] == counts["fetch"]
        return counts["fetch"], sorted(places)

    off = one_run()
    monkeypatch.setenv("YAJANG_AREAS", "1")
    on = one_run()
    assert off == on and off[0] == 10  # 5곳 × (인구, 도시데이터). 새 6곳 때문에 늘지 않는다
    assert not any("None" in p for p in on[1])


# ---------------------------------------------------------------- 재계산·신고 접수
def test_recompute_area_list_follows_switch(monkeypatch):
    from app.domain.signal import service

    seen: dict[str, Any] = {}

    async def fake_load(conn: Any, area_ids: list[str], cfg: Any, now: Any = None) -> Any:
        seen["ids"] = list(area_ids)
        raise RuntimeError("stop")

    @asynccontextmanager
    async def fake_tx(*a: Any, **k: Any):  # noqa: ANN202
        yield object()

    monkeypatch.setattr(service.inputs, "load_inputs", fake_load)
    monkeypatch.setattr(service.db, "tx", fake_tx)

    async def cfg() -> dict[str, Any]:
        return CFG

    monkeypatch.setattr(service, "load_cfg", cfg)
    with pytest.raises(RuntimeError):
        run(service.recompute("live", None, None, now=NOW))
    assert seen["ids"] == BASE
    with pytest.raises(RuntimeError):
        run(service.recompute("live", None, ["kondae", "yj-serosu"], now=NOW))
    assert seen["ids"] == ["kondae"]  # 꺼짐: 지정해도 새 6곳은 빠진다
    monkeypatch.setenv("YAJANG_AREAS", "1")
    with pytest.raises(RuntimeError):
        run(service.recompute("live", None, None, now=NOW))
    assert seen["ids"] == list(ALL_AREA_IDS)


def test_report_intake_query_filters_to_visible_areas():
    from app.routers import public_reports

    assert "z.area_id = any(%(shown)s)" in public_reports.INSERT_SQL


def test_public_signal_404_for_hidden_area():
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    r = c.get("/api/v1/public/signal", params={"area": "yj-sangbong"})
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"
    r = c.get("/api/v1/public/signal", params={"area": "nope"})
    assert r.status_code == 404


def test_areas_router_pop_note_only_for_non_live():
    from app.routers.areas import _POP_OFF, _POP_ON

    assert "'live'" in _POP_OFF and "pop_mode" not in _POP_OFF.replace("as pop_mode", "")  # 꺼짐: 열을 읽지 않는다
    assert "a.pop_mode" in _POP_ON and "a.pop_source_area_id" in _POP_ON
