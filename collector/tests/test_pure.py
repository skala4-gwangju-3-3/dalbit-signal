"""순수 함수 시험. DB·네트워크·원자료 없이 돈다(재생 발췌 시험만 파일이 있을 때)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import load_archive as la
import load_permits as lp
import load_sdot as ls
from common import parse_env_text
from compute_residential import combine_dongs, hourly_means, night_of, parse_row, residential_ratio
from shp import polygon_wkt, signed_area

KST = timezone(timedelta(hours=9))


# ---- 좌표 변환 ----
def test_5174_to_4326_known_point():
    # 성동구 성덕정길 150 근처 인허가 점. 같은 점을 카카오 주소 검색과 비교한 검증(20곳 중앙값 1.3 m)을 통과한 변환식의 값.
    lon, lat = lp.make_transformer("epsg").transform(205222.486515292, 448231.135811849)
    assert lon == pytest.approx(127.059877, abs=2e-5)
    assert lat == pytest.approx(37.536316, abs=2e-5)


def test_towgs84_variant_is_close_to_default():
    x, y = 205222.486515292, 448231.135811849
    a = lp.make_transformer("epsg").transform(x, y)
    b = lp.make_transformer("towgs84").transform(x, y)
    assert lp.haversine_m(a[0], a[1], b[0], b[1]) < 5


def test_haversine_one_degree_lat():
    assert lp.haversine_m(127.0, 37.0, 127.0, 38.0) == pytest.approx(111195, rel=1e-3)


def test_clean_road_address():
    assert lp.clean_road_address("서울특별시 광진구 능동로 103, 1층 (화양동)") == "서울특별시 광진구 능동로 103"
    assert lp.clean_road_address("서울특별시 성동구 성덕정길 150 (성수동2가)") == "서울특별시 성동구 성덕정길 150"


# ---- 인허가: 상호·전화 열을 읽지 않는다 ----
HEADER = ["OPNSFTEAMCODE", "MGTNO", "TRDSTATEGBN", "SITETEL", "RDNWHLADDR", "BPLCNM", "UPTAENM", "X", "Y"]


def test_select_columns_excludes_name_and_phone():
    ix = lp.select_columns(["\ufeff" + HEADER[0], *HEADER[1:]])
    assert set(ix) == {"MGTNO", "TRDSTATEGBN", "UPTAENM", "X", "Y"}
    assert not set(ix) & set(lp.FORBIDDEN)
    assert "BPLCNM" not in ix and "SITETEL" not in ix


def test_select_columns_with_address_for_verification_still_excludes_forbidden():
    ix = lp.select_columns(HEADER, lp.VERIFY_EXTRA)
    assert "RDNWHLADDR" in ix and "BPLCNM" not in ix and "SITETEL" not in ix


def test_select_columns_rejects_forbidden_request():
    with pytest.raises(ValueError):
        lp.select_columns(HEADER, ("BPLCNM",))


def test_read_permit_file_keeps_only_open_deduped_and_no_secret_columns(tmp_path: Path):
    f = tmp_path / "성동구_일반음식점_LOCALDATA_072404_SD_20261216.csv"
    rows = [
        HEADER,
        ["3030000", "A-1", "01", "02-111-2222", "서울 성동구 어딘가 1", "비밀상호가게", "한식", "205222.486515292", "448231.135811849"],
        ["3030000", "A-1", "01", "02-111-2222", "서울 성동구 어딘가 1", "비밀상호가게", "한식", "205222.486515292", "448231.135811849"],  # 중복
        ["3030000", "A-2", "03", "02-333-4444", "", "폐업가게", "분식", "205000", "448000"],  # 폐업
        ["3030000", "A-3", "01", "", "", "좌표없음", "분식", "", ""],  # 결측
        ["3030000", "A-4", "01", "", "", "서울밖", "분식", "100", "100"],  # 변환은 되지만 서울 밖
    ]
    f.write_text("\ufeff" + "\n".join(",".join(r) for r in rows) + "\n", encoding="utf-8")
    st, addrs = lp.read_permit_file(f, lp.make_transformer("epsg"), with_addr=True)
    assert (st.rows, st.open_rows, st.closed_rows, st.dup_open, st.missing_xy, st.out_of_sane, st.kept) == (5, 4, 1, 1, 1, 1, 1)
    assert st.gu == "성동구" and st.dataset == "OA-18655" and st.source == "LOCALDATA_072404_SD_20261216"
    dumped = json.dumps([list(map(str, it)) for it in st.items], ensure_ascii=False) + json.dumps(addrs, ensure_ascii=False)
    assert "비밀상호가게" not in dumped and "02-111-2222" not in dumped
    assert addrs == {"A-1": "서울 성동구 어딘가 1"}


# ---- 비밀 파일 파싱 ----
def test_parse_env_text():
    env = parse_env_text("# c\nA=1\n export B = 'x y' \nC=\"z\" # n\nD=v # c\n\nbad line\n")
    assert env == {"A": "1", "B": "x y", "C": "z", "D": "v"}


# ---- shapefile 도우미 ----
def test_polygon_wkt_outer_clockwise_and_hole():
    outer = [(0, 0), (0, 10), (10, 10), (10, 0), (0, 0)]  # 시계(음수)
    hole = [(2, 2), (4, 2), (4, 4), (2, 4), (2, 2)]  # 반시계(양수)
    assert signed_area(outer[:-1]) < 0 < signed_area(hole[:-1])
    wkt = polygon_wkt([outer, hole])
    assert wkt.startswith("MULTIPOLYGON((") and wkt.count("(") == 4  # MULTIPOLYGON( + 폴리곤 + 두 고리


# ---- ppltn / citydata 파싱 ----
PPLTN = {
    "RESULT": {"RESULT.CODE": "INFO-000"},
    "SeoulRtd.citydata_ppltn": [
        {
            "AREA_CONGEST_LVL": "약간 붐빔",
            "AREA_PPLTN_MIN": "30,000",
            "AREA_PPLTN_MAX": "32000",
            "RESNT_PPLTN_RATE": "70.3",
            "PPLTN_TIME": "2026-12-16 01:00",
            "FCST_PPLTN": [
                {"FCST_TIME": "2026-12-16 02:00", "FCST_CONGEST_LVL": "여유", "FCST_PPLTN_MIN": "7000", "FCST_PPLTN_MAX": "7500"},
                {"FCST_TIME": "bad", "FCST_CONGEST_LVL": "여유"},
            ],
        }
    ],
}


def test_parse_ppltn_line():
    s = la.parse_line("ppltn", {"fetched_at": "2026-12-16T01:28:58+09:00", "place": "성수카페거리", "body": PPLTN})
    assert s["congest_lvl"] == "약간 붐빔" and (s["ppltn_min"], s["ppltn_max"]) == (30000, 32000)
    assert s["data_time"] == datetime(2026, 12, 16, 1, 0, tzinfo=KST)
    assert s["fcst"] == [{"t": "2026-12-16T02:00+09:00", "lvl": "여유", "min": 7000, "max": 7500}]  # 깨진 항목은 건너뜀
    assert s["resnt_rate"] == 70.3 and s["weather"] is None and s["kind"] == "ppltn"


def test_parse_citydata_line_weather():
    body = {
        "RESULT": {"RESULT.CODE": "INFO-000"},
        "CITYDATA": {
            "LIVE_PPLTN_STTS": PPLTN["SeoulRtd.citydata_ppltn"],
            "WEATHER_STTS": [
                {
                    "WEATHER_TIME": "2026-12-16 01:20",
                    "TEMP": "7.0",
                    "PRECPT_TYPE": "없음",
                    "PCP_MSG": "비 또는 눈 소식이 없어요.",
                    "FCST24HOURS": [
                        {"FCST_DT": "202612160200", "TEMP": "6", "RAIN_CHANCE": "30", "PRECPT_TYPE": "없음", "SKY_STTS": "흐림"},
                        {"TEMP": "6"},  # FCST_DT 없음 → 건너뜀
                    ],
                }
            ],
        },
    }
    s = la.parse_line("citydata", {"fetched_at": "2026-12-16T01:28:58+09:00", "place": "건대입구역", "body": body})
    assert s["weather"] == {
        "time": "2026-12-16T01:20+09:00",
        "temp": 7.0,
        "precpt_type": "없음",
        "pcp_msg": "비 또는 눈 소식이 없어요.",
        "fcst24": [{"dt": "2026-12-16T02:00+09:00", "temp": 6.0, "rain_chance": 30, "precpt_type": "없음", "sky": "흐림"}],
    }


def test_parse_line_rejects_bad_responses():
    with pytest.raises(ValueError):
        la.parse_line("ppltn", {"fetched_at": "2026-12-16T01:28:58+09:00", "body": {"RESULT": {"RESULT.CODE": "ERROR-500"}}})
    with pytest.raises(ValueError):
        la.parse_line("ppltn", {"fetched_at": "2026-12-16T01:28:58+09:00", "body": {"SeoulRtd.citydata_ppltn": [{"AREA_CONGEST_LVL": "??"}]}})


def test_iter_lines_tolerates_truncated_gzip(tmp_path: Path):
    import gzip

    p = tmp_path / "x.jsonl.gz"
    p.write_bytes(gzip.compress(b'{"a":1}\n{"a":2}\n' * 2000))
    data = p.read_bytes()
    p.write_bytes(data[: len(data) // 2])  # 쓰는 중에 읽은 것처럼 끊김
    got = list(la.iter_lines(p))
    assert 0 < len(got) < 4000  # 오류 없이 읽은 데까지


def test_replay_fixture_if_present():
    fx = Path(__file__).resolve().parent.parent / "fixtures" / "replay" / "2026-12-16.jsonl"
    if not fx.exists():
        pytest.skip("발췌 파일 없음")
    assert fx.stat().st_size <= 3_000_000
    n = 0
    for line in fx.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        assert set(r) == {"kind", "place", "fetched_at", "body"}
        la.parse_line(r["kind"], r)
        if r["kind"] == "citydata":
            assert set(r["body"]) == {"CITYDATA"} and set(r["body"]["CITYDATA"]) == {"LIVE_PPLTN_STTS", "WEATHER_STTS"}
        n += 1
    assert n > 0


# ---- 소음 집계 ----
def _t(day, hh, mm=7):
    return datetime(2026, 11, day, hh, mm, tzinfo=KST)


def test_parse_time_and_noise():
    assert ls.parse_time("2026-11-02_00:07:00") == datetime(2026, 11, 2, 0, 7, tzinfo=KST)
    assert ls.parse_time("2026-10-20_11-07-20") == datetime(2026, 10, 20, 11, 7, 20, tzinfo=KST)
    assert ls.parse_time("garbage") is None
    assert ls.parse_noise("44") == 44.0 and ls.parse_noise("97.") == 97.0
    assert ls.parse_noise("*****") is None and ls.parse_noise("") is None and ls.parse_noise("0") is None and ls.parse_noise("999") is None


def test_aggregate_hourly_groups_by_kst_hour():
    recs = [
        (_t(2, 0, 7), 60.0, 50.0, 40.0),
        (_t(2, 0, 37), 70.0, 54.0, 45.0),
        (_t(2, 1, 7), None, None, None),  # 전부 결측 → 시간 자체를 뺀다
        (_t(2, 2, 7), 55.0, None, 41.0),  # 평균만 결측
    ]
    h = ls.aggregate_hourly(recs)
    assert h[_t(2, 0, 0)] == (52.0, 70.0, 40.0)
    assert _t(2, 1, 0) not in h
    assert h[_t(2, 2, 0)] == (None, 55.0, 41.0)


# ---- 제외 규칙 ----
def _week(values_by_hour):
    start = ls.LAST_WEEK[0]
    return {start + timedelta(hours=i): (v, v, v) for i, v in values_by_hour.items() if v is not None}


def test_exclusion_flat_values():
    ev = ls.evaluate_sensor(_week({i: 35.0 + (0.1 if i % 2 else 0) for i in range(168)}))
    assert ev["excluded"] and ev["reason"] == "flat_values" and ev["std_7d"] < 0.5 and ev["missing_rate_7d"] == 0


def test_exclusion_too_many_missing():
    ev = ls.evaluate_sensor(_week({i: (40.0 + i % 7 if i < 100 else None) for i in range(168)}))  # 68/168 = 40% 결측
    assert ev["excluded"] and ev["reason"] == "too_many_missing" and ev["missing_rate_7d"] == pytest.approx(0.4048, abs=1e-3)


def test_exclusion_no_data_is_too_many_missing():
    ev = ls.evaluate_sensor({})
    assert ev["excluded"] and ev["reason"] == "too_many_missing" and ev["std_7d"] is None and ev["last_seen"] is None


def test_exclusion_ok_sensor_and_boundaries():
    ok = ls.evaluate_sensor(_week({i: 45.0 + (i % 24) * 0.5 for i in range(168)}))
    assert not ok["excluded"] and ok["reason"] is None
    # 결측 정확히 30%는 제외 아님(> 이어야 제외): 168*0.3 = 50.4 → 50개 결측 = 29.76%
    edge = ls.evaluate_sensor(_week({i: (40.0 + i % 7 if i >= 50 else None) for i in range(168)}))
    assert not edge["excluded"]
    # 지난주 밖 값은 판정에 안 쓴다
    old = {ls.LAST_WEEK[0] - timedelta(hours=i + 1): (40.0, 40.0, 40.0) for i in range(200)}
    assert ls.evaluate_sensor(old)["reason"] == "too_many_missing"


# ---- 주거 비율 ----
def test_night_of_and_ratio():
    assert night_of(date(2026, 11, 7), 4) == date(2026, 11, 6)  # 토 새벽 4시 = 금 밤
    assert night_of(date(2026, 11, 6), 23) == date(2026, 11, 6)
    assert residential_ratio(28752, 36193) == pytest.approx(0.7944, abs=1e-4)
    assert round(residential_ratio(28752, 36193), 3) == 0.794
    with pytest.raises(ZeroDivisionError):
        residential_ratio(1, 0)


def test_hourly_means_friday_saturday_nights_only():
    recs = [
        (date(2026, 11, 6), 23, 100.0),  # 금 23시 → 금 밤
        (date(2026, 11, 7), 4, 80.0),  # 토 04시 → 금 밤
        (date(2026, 11, 7), 23, 120.0),  # 토 23시 → 토 밤
        (date(2026, 11, 8), 4, 60.0),  # 일 04시 → 토 밤
        (date(2026, 11, 9), 23, 999.0),  # 월 → 제외
        (date(2026, 11, 10), 4, 999.0),  # 화 04시 → 월 밤 → 제외
    ]
    m = hourly_means(recs)
    assert m == {23: 110.0, 4: 70.0}
    assert round(residential_ratio(m[4], m[23]), 3) == 0.636


def test_parse_row_and_combine():
    assert parse_row(['"20261101"', '"04"', '"11215710     "', '"28752.5"']) == (date(2026, 11, 1), 4, "11215710", 28752.5)
    assert parse_row(["x"]) is None
    c = combine_dongs({"a": {4: 1.0, 23: 2.0}, "b": {4: 3.0, 23: 4.0, 5: 9.0}}, ["a", "b"])
    assert c == {4: 4.0, 23: 6.0}


# ---------- 운영 상권 5곳 ----------


def test_areas_table_and_parse():
    import common

    assert list(common.AREAS) == ["seongsu-cafe", "kondae", "sadang", "garosu", "changdong"]
    assert {v[0] for v in common.AREAS.values()} == {"POI068", "POI015", "POI029", "POI059", "POI079"}
    assert common.parse_areas(None, common.NEW_AREAS) == ["sadang", "garosu", "changdong"]
    assert common.parse_areas("all", ()) == list(common.AREAS)
    assert common.parse_areas("garosu, sadang", ()) == ["garosu", "sadang"]
    with pytest.raises(SystemExit):
        common.parse_areas("gangnam", ())


def test_archive_places_follow_areas_table():
    import load_archive

    assert load_archive.PLACE_TO_AREA["창동 신경제 중심지"] == "changdong" and len(load_archive.PLACE_TO_AREA) == 5


def test_permit_files_cover_new_gu():
    import load_permits

    assert {"동작구", "관악구", "서초구", "강남구", "도봉구", "노원구"} <= set(load_permits.FILES)
    assert load_permits.DATASET_BY_GU["성동구"] == "OA-18655" and load_permits.DATASET_BY_GU["노원구"] == "LOCALDATA_072404_NW"


def test_pick_dongs_overlap_threshold():
    import compute_residential as cr

    ov = [("sadang", "11590620", "서울특별시 동작구 사당1동", 147434, 42.5), ("sadang", "11650610", "서울특별시 서초구 방배2동", 129042, 37.2),
          ("sadang", "11000000", "서울특별시 어딘가 작은동", 100, 9.9), ("garosu", "11680510", "서울특별시 강남구 신사동", 648031, 99.1)]
    assert cr.pick_dongs(ov, "sadang") == [("11590620", "사당1동", 42.5), ("11650610", "방배2동", 37.2)]
    assert [c for c, _n, _p in cr.pick_dongs(ov, "garosu")] == ["11680510"]


# ---- P22 달빛야장 6곳 ----
def test_yj_areas_are_separate_from_areas():
    import common

    assert not set(common.YJ_AREAS) & set(common.AREAS)  # AREAS 에 섞이면 load_places·load_archive 사전이 덮어써진다
    assert len(common.YJ_AREAS) == 6 and all(a.startswith("yj-") for a in common.YJ_AREAS)
    assert len(common.AREAS) == 5


def test_parse_area_ids_accepts_yajang_and_keeps_all_as_five():
    import common

    assert common.parse_area_ids("yajang", ()) == list(common.YJ_AREAS)
    assert common.parse_area_ids("all", ()) == list(common.AREAS)
    assert common.parse_area_ids("kondae,yj-sangbong,kondae", ()) == ["kondae", "yj-sangbong"]
    with pytest.raises(SystemExit):
        common.parse_area_ids("yj-nowhere", ())
    with pytest.raises(SystemExit):
        common.parse_areas("yj-sangbong", ())  # 예전 함수는 기존 5곳만 받는다(동작 불변)


def test_parse_area_dongs_and_yajang_dongs():
    import common
    import compute_residential as cr

    assert cr.parse_area_dongs("yj-sangbong=11260000,yj-sadang1=11590620+11620630") == {
        "yj-sangbong": ["11260000"], "yj-sadang1": ["11590620", "11620630"]}
    for bad in ("yj-sangbong", "yj-sangbong=123", "nowhere=11260000"):
        with pytest.raises(SystemExit):
            cr.parse_area_dongs(bad)
    d = cr.yajang_dongs()
    assert set(d) == set(common.YJ_AREAS) - {"yj-sangbong"}  # 상봉은 동 코드 확정 전이라 빠진다
    assert d["yj-kondae-mat"] == ["11215710"]


def test_permit_files_cover_nine_gu():
    assert len({gu for gu, _ in lp.FILES.values()}) == 9 and "중랑구" in lp.FILES


# ---- R3R-12: 기본 원자료 경로에 내부 폴더 이름이 없다 ----
def test_raw_dir_default_has_no_internal_folder_names(monkeypatch):
    import importlib

    import common

    monkeypatch.delenv("DALBIT_RAW_DIR", raising=False)
    try:
        importlib.reload(common)
        assert "작업기록" not in str(common.RAW) and "분석" not in str(common.RAW)
        monkeypatch.setenv("DALBIT_RAW_DIR", "/tmp/raw-src")
        importlib.reload(common)
        assert common.RAW == Path("/tmp/raw-src")
    finally:
        monkeypatch.delenv("DALBIT_RAW_DIR", raising=False)
        importlib.reload(common)
