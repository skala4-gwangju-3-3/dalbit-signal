"""서울 응답 파서(실제 수집 파일의 줄), 기상청 격자·파서, 신선도 판정."""
from __future__ import annotations

import gzip
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.adapters import kma, seoul
from app.domain.collect.freshness import freshness

KST = seoul.KST
DATA = Path(__file__).resolve().parent / "data" / "replay_sample.jsonl"
# 수집 원자료(저장소 밖). 없으면 그 시험은 건너뛴다.
RAW_ROOT = Path(os.environ.get("DALBIT_DATA_DIR") or Path(__file__).resolve().parents[4] / "data" / "raw")
NOW = datetime(2026, 12, 16, 4, 0, tzinfo=KST)


def _sample(kind: str, place: str) -> dict:
    for line in DATA.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if rec["kind"] == kind and rec["place"] == place:
            return rec
    raise AssertionError("sample missing")


def test_parse_ppltn_real_line():
    rec = _sample("ppltn", "성수카페거리")
    s = seoul.parse_ppltn(rec["body"], NOW)
    assert s["congest_lvl"] == "여유"
    assert s["data_time"] == datetime(2026, 12, 16, 1, 0, tzinfo=KST)
    assert (s["ppltn_min"], s["ppltn_max"]) == (7500, 8000) and isinstance(s["ppltn_min"], int)
    assert s["resnt_rate"] == 70.3
    assert len(s["fcst"]) == 12 and s["weather"] is None
    assert s["fcst"][0] == {"t": "2026-12-16T02:00+09:00", "lvl": "여유", "min": 7000, "max": 7500}
    assert s["fcst"][-1]["lvl"] == "붐빔" and s["fcst"][-1]["t"] == "2026-12-16T13:00+09:00"


def test_parse_citydata_real_line_has_weather():
    rec = _sample("citydata", "성수카페거리")
    s = seoul.parse_citydata(rec["body"], NOW)
    w = s["weather"]
    assert w["temp"] == 7.0 and w["precpt_type"] == "없음" and w["pcp_msg"] == "비 또는 눈 소식이 없어요."
    assert w["time"] == "2026-12-16T01:20+09:00"
    assert len(w["fcst24"]) == 24
    assert w["fcst24"][0] == {"dt": "2026-12-16T02:00+09:00", "temp": 6.0, "rain_chance": 30, "precpt_type": "없음", "sky": "흐림"}
    assert s["data_time"].tzinfo is not None and len(s["fcst"]) == 12


@pytest.mark.skipif(not (RAW_ROOT / "ppltn" / "2026-12-16.jsonl").exists(), reason="노트북 원자료가 이 기계에 없음(보조 시험)")
def test_parse_every_raw_file_line_if_present():
    n = 0
    for line in (RAW_ROOT / "ppltn" / "2026-12-16.jsonl").read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        seoul.parse_ppltn(rec["body"], NOW)
        n += 1
    gz = RAW_ROOT / "citydata" / "2026-12-16.jsonl.gz"
    if gz.exists():
        with gzip.open(gz, "rt", encoding="utf-8") as f:
            for line in f:
                seoul.parse_citydata(json.loads(line)["body"], NOW)
                n += 1
    assert n >= 100


def test_parse_errors_have_codes_only():
    with pytest.raises(seoul.SeoulError) as e:
        seoul.parse_ppltn({"RESULT": {"RESULT.CODE": "ERROR-500", "RESULT.MESSAGE": "x"}}, NOW)
    assert e.value.code == "api_result"
    with pytest.raises(seoul.SeoulError) as e2:
        seoul.parse_ppltn({"SeoulRtd.citydata_ppltn": []}, NOW)
    assert e2.value.code == "parse_empty"


def test_url_is_encoded_and_key_never_in_errors(monkeypatch):
    url = seoul.build_url("ppltn", "성수카페거리", "KEY123")
    assert url.startswith("http://openapi.seoul.go.kr:8088/KEY123/json/citydata_ppltn/1/5/") and "%EC%84%B1" in url
    assert seoul.build_url("citydata", "건대입구역", "K").split("/json/")[1].startswith("citydata/1/5/")

    class Boom(httpx.AsyncClient):
        async def get(self, url, **kw):  # noqa: ANN001, ANN003, ANN201
            raise httpx.ConnectError(f"cannot connect {url}")

    monkeypatch.setenv("SEOUL_OPENAPI_KEY", "SUPERSECRETKEY")
    import asyncio

    async def go() -> str:
        async with Boom() as c:
            try:
                await seoul.fetch("ppltn", "성수카페거리", c)
            except seoul.SeoulError as e:
                return f"{e} {e.code} {e!r}"
        return ""

    out = asyncio.run(go())
    assert out and "SUPERSECRETKEY" not in out and "http_ConnectError" in out


def test_kma_url_uses_https():
    assert kma.URL.startswith("https://apis.data.go.kr/")


def test_kma_grid_seoul_city_hall_is_60_127():
    assert kma.latlon_to_grid(37.5663, 126.9779) == (60, 127)


def test_kma_grid_for_two_areas_is_same_cell():
    assert kma.latlon_to_grid(37.542277, 127.055602) == kma.latlon_to_grid(37.540005, 127.067182) == (61, 126)


def test_kma_base_datetime():
    assert kma.base_datetime(datetime(2026, 12, 16, 15, 0, tzinfo=KST)) == ("20261216", "1400")
    assert kma.base_datetime(datetime(2026, 12, 16, 14, 5, tzinfo=KST)) == ("20261216", "1100")  # 발표 10분 뒤부터
    assert kma.base_datetime(datetime(2026, 12, 16, 1, 0, tzinfo=KST)) == ("20261215", "2300")


def test_kma_parse_items():
    body = {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": [
        {"fcstDate": "20261216", "fcstTime": "1500", "category": "TMP", "fcstValue": "7"},
        {"fcstDate": "20261216", "fcstTime": "1500", "category": "POP", "fcstValue": "30"},
        {"fcstDate": "20261216", "fcstTime": "1500", "category": "SKY", "fcstValue": "4"},
        {"fcstDate": "20261216", "fcstTime": "1600", "category": "PTY", "fcstValue": "1"},
    ]}}}}  # fmt: skip
    rows = kma.parse_items(body)
    assert rows[0] == {"dt": datetime(2026, 12, 16, 15, 0, tzinfo=KST), "temp": 7.0, "pop": 30, "sky": 4}
    assert rows[1]["pty"] == 1
    with pytest.raises(kma.KmaError):
        kma.parse_items({"response": {"header": {"resultCode": "30"}}})


def test_kma_without_key_raises_no_key(monkeypatch):
    import asyncio

    monkeypatch.delenv("KMA_SERVICE_KEY", raising=False)
    with pytest.raises(kma.KmaError) as e:
        asyncio.run(kma.fetch_forecast(60, 127, NOW))
    assert e.value.code == "no_key"


def test_freshness_rules():
    now = datetime(2026, 12, 16, 22, 0, tzinfo=KST)
    ok = {"mode": "live", "latest_source": "server", "now": now}
    assert freshness(last_fetched_at=now - timedelta(minutes=4), fail_streak=0, **ok) == "fresh"
    assert freshness(last_fetched_at=now - timedelta(minutes=10), fail_streak=0, **ok) == "fresh"
    assert freshness(last_fetched_at=now - timedelta(minutes=11), fail_streak=0, **ok) == "stale"
    assert freshness(last_fetched_at=now - timedelta(minutes=1), fail_streak=1, **ok) == "fresh"
    assert freshness(last_fetched_at=now - timedelta(minutes=1), fail_streak=2, **ok) == "stale"
    assert freshness(last_fetched_at=None, fail_streak=0, **ok) == "missing"
    assert freshness(mode="replay", last_fetched_at=None, fail_streak=0, latest_source=None, now=now) == "replay"
    assert freshness(mode="live", last_fetched_at=now, fail_streak=0, latest_source="replay", now=now) == "replay"
