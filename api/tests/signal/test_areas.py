"""운영 상권 5곳: 목록·순서·구역·가게·신호·예보 대 실제·가정 바꿔 보기·QR·신고 0건 집계·다시 계산·수집 제한.

새 세 곳(사당역·가로수길·창동 신경제 중심지)에는 가상 신고를 넣지 않는다(시연 배너 '가상 신고 120건' 유지).
DB 시험은 모두 롤백 연결 안에서 돈다(운영 DB에 남는 것 없음).
"""
from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import get_args
from uuid import uuid4

import pytest
import yaml
from _dbenv import client_in_tx, needs_data, needs_db, rollback_conn
from _schema import assert_valid

from app.core.areas import ALL_AREA_IDS, AREA_IDS, AreaId, _env_switch, known
from app.core.auth import Principal
from app.domain.collect import service as collect_service
from app.domain.signal import inputs
from app.domain.signal.engine import KST, night_date

NEW = ("sadang", "garosu", "changdong")
PREFIX = {"seongsu-cafe": "SS", "kondae": "KD", "sadang": "SD", "garosu": "GR", "changdong": "CD"}
POI = {"seongsu-cafe": "POI068", "kondae": "POI015", "sadang": "POI029", "garosu": "POI059", "changdong": "POI079"}
OPENAPI = Path(__file__).resolve().parents[3] / "contracts" / "openapi.yaml"


def staff(role: str, areas: list[str] | None = None) -> Principal:
    return Principal(user_id=uuid4(), role=role, display_name="시험", store_id=None, area_ids=list(AREA_IDS) if areas is None else areas)


# ---------- 한 곳에서 읽는 목록 ----------


def test_area_ids_one_source_matches_literal_and_contract():
    assert AREA_IDS == ("seongsu-cafe", "kondae", "sadang", "garosu", "changdong")  # 화면 순서, 시연 기본(성수) 맨 앞
    assert get_args(AreaId) == ALL_AREA_IDS  # 새 6곳(yj-*)까지: 스위치 꺼짐일 때의 가림은 서비스 계층이 한다
    spec = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
    schemas = spec["components"]["schemas"]
    assert tuple(schemas["AreaId"]["enum"]) == ALL_AREA_IDS
    zre, cre = re.compile(schemas["ZoneId"]["pattern"]), re.compile(schemas["PublicCode"]["pattern"])
    for p in PREFIX.values():
        assert zre.match(f"{p}-1") and cre.match(f"{p}1-K7QM")
    assert not zre.match("XX-1")


def test_known_keeps_order_and_falls_back_to_all():
    assert known(["changdong", "seongsu-cafe", "nope"]) == ["seongsu-cafe", "changdong"]
    assert known([]) == known(None) == list(AREA_IDS)
    assert known(["nope"]) == list(AREA_IDS)


def test_public_report_code_accepts_new_prefixes():
    from app.routers.public_reports import CODE_RE

    assert all(CODE_RE.match(f"{p}2-K7QM") for p in PREFIX.values()) and not CODE_RE.match("XX2-K7QM")


# ---------- DB 행 ----------


_ON = _env_switch() is True  # 기능 스위치 켬 시험(YAJANG_AREAS=1)이면 상권 11곳


@needs_db
@needs_data
@pytest.mark.asyncio
async def test_db_has_five_areas_twenty_zones_and_seed_stores():
    async with rollback_conn() as conn:
        cur = await conn.execute(
            "select id, poi_code, code_prefix, geom_source, is_demo_primary, extensions.st_isvalid(geom) as ok, cardinality(admin_dong_codes) as dongs"
            " from app.areas where id not like 'yj-%'"  # 달빛야장 6곳(0094)은 따로 본다
        )
        areas = {r["id"]: r for r in await cur.fetchall()}
        assert set(areas) == set(AREA_IDS)
        assert [a for a in AREA_IDS if areas[a]["is_demo_primary"]] == ["seongsu-cafe"]
        for a in AREA_IDS:
            assert areas[a]["poi_code"] == POI[a] and areas[a]["code_prefix"] == PREFIX[a] and areas[a]["ok"]
            assert areas[a]["geom_source"] != "bbox_placeholder" and areas[a]["dongs"] >= 1  # 원본 경계·행정동 적재 끝
        cur = await conn.execute(
            "select z.id, z.area_id, z.zone_no, z.qr_token, z.is_provisional, extensions.st_isempty(z.geom) as empty,"
            " (select count(*)::int from app.stores s where s.zone_id = z.id and s.active) as stores,"
            " (select count(*)::int from app.stores s where s.zone_id = z.id and s.active and extensions.st_contains(z.geom, s.geom)) as inside"
            " from app.zones z where z.area_id not like 'yj-%' order by z.id"
        )
        zones = await cur.fetchall()
        assert len(zones) == 20
        for a in AREA_IDS:
            mine = [z for z in zones if z["area_id"] == a]
            assert [z["id"] for z in mine] == [f"{PREFIX[a]}-{n}" for n in (1, 2, 3, 4)]
            assert all(re.fullmatch(r"[A-Za-z0-9_-]{8,32}", z["qr_token"]) and not z["empty"] for z in mine)
        for z in zones:
            if z["area_id"] in NEW:
                assert z["is_provisional"] and z["stores"] == 3 and z["inside"] == 3  # 구역마다 가게 3곳, 모두 구역 안
        assert len({z["qr_token"] for z in zones}) == 20
        cur = await conn.execute("select area_id, residential_ratio from app.area_coefficients where area_id = any(%s)", (list(NEW),))
        assert all(r["residential_ratio"] is not None for r in await cur.fetchall())


@needs_db
@pytest.mark.asyncio
async def test_new_areas_have_no_virtual_reports():
    async with rollback_conn() as conn:
        cur = await conn.execute(
            "select count(*)::int as n from app.reports where area_id = any(%s) and (is_synthetic or is_demo_case)"
            " and not is_test and archived_at is null",  # 시험이 만들고 보관 처리한 신고는 빼고
            (list(NEW),),
        )
        assert (await cur.fetchone())["n"] == 0


# ---------- 목록 API ----------


@needs_db
@needs_data
@pytest.mark.asyncio
async def test_areas_list_five_in_order_with_four_zones_each(monkeypatch):
    async with client_in_tx(monkeypatch, staff("ops")) as (c, _):
        res = await c.get("/api/v1/areas")
        assert res.status_code == 200
        body = res.json()
        assert_valid("AreaList", body)
        assert [a["id"] for a in body["areas"]] == list(AREA_IDS)
        assert sum(len(a["zones"]) for a in body["areas"]) == 20
        for a in body["areas"]:
            assert [z["id"] for z in a["zones"]] == [f"{PREFIX[a['id']]}-{n}" for n in (1, 2, 3, 4)]
            assert all(z["qr_token"] for z in a["zones"]) and len(a["stores"]) == 12
            assert isinstance(a["open_restaurants"], int) and a["open_restaurants"] > 0
        cd = next(a for a in body["areas"] if a["id"] == "changdong")
        assert cd["name"] == "창동 신경제 중심지"  # 짧은 표시명('창동')은 프론트 라벨이 정한다(계약 필드 추가 없음)


@needs_db
@pytest.mark.asyncio
async def test_areas_list_follows_profile_scope(monkeypatch):
    async with client_in_tx(monkeypatch, staff("duty", ["garosu", "kondae"])) as (c, _):
        res = await c.get("/api/v1/areas")
        assert [a["id"] for a in res.json()["areas"]] == ["kondae", "garosu"]  # 순서는 AREA_IDS
    async with client_in_tx(monkeypatch, staff("gu", [])) as (c, _):
        res = await c.get("/api/v1/areas")
        assert res.json()["areas"] == []  # 맡은 상권이 비면 전체가 아니라 아무것도 안 준다(L02, A-13)
    async with client_in_tx(monkeypatch, staff("ops", [])) as (c, _):
        res = await c.get("/api/v1/areas")
        assert [a["id"] for a in res.json()["areas"]] == list(ALL_AREA_IDS if _ON else AREA_IDS)  # 운영은 전체. 스위치 켬이면 11곳


# ---------- 신호·예보 대 실제·가정 ----------


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize("area", NEW)
async def test_new_area_signal_paths(monkeypatch, area):
    tonight = night_date(datetime.now(KST))
    async with client_in_tx(monkeypatch, staff("ops")) as (c, _):
        res = await c.get("/api/v1/public/signal", params={"area": area})
        assert res.status_code == 200
        assert_valid("PublicSignal", res.json())
        res = await c.get("/api/v1/signals", params={"area": area})
        assert res.status_code == 200
        board = res.json()
        assert_valid("SignalBoard", board)
        assert board["area_id"] == area and {z["id"] for z in board["zones"]} == {f"{PREFIX[area]}-{n}" for n in (1, 2, 3, 4)}
        res = await c.get("/api/v1/signals", params={"area": area, "wi_congest": "붐빔", "wi_temp_c": "3", "wi_precip": "true"})
        assert res.status_code == 200
        assert_valid("SignalBoard", res.json())
        res = await c.get("/api/v1/signals", params={"area": area, "run": "daily_15", "date": tonight.isoformat()})
        assert res.status_code == 200
        assert_valid("SignalBoard", res.json())
        res = await c.get("/api/v1/signals/compare", params={"area": area, "date": tonight.isoformat()})
        assert res.status_code == 200
        assert_valid("SignalCompare", res.json())


@needs_db
@pytest.mark.asyncio
async def test_unknown_area_still_rejected(monkeypatch):
    async with client_in_tx(monkeypatch, staff("ops")) as (c, _):
        assert (await c.get("/api/v1/public/signal", params={"area": "gangnam"})).status_code == 404
        assert (await c.get("/api/v1/signals", params={"area": "gangnam"})).status_code == 422


@needs_db
@pytest.mark.asyncio
async def test_recompute_live_covers_five_areas(monkeypatch):
    monkeypatch.setenv("INTERNAL_CRON_SECRET", "test-secret-xyz")
    h = {"X-Internal-Secret": "test-secret-xyz"}
    async with client_in_tx(monkeypatch) as (c, conn):
        res = await c.post("/api/internal/signals/recompute", json={"run": "live", "date": "2099-01-03"}, headers=h)
        assert res.status_code == 200
        assert_valid("RecomputeResult", res.json())
        assert res.json()["cells_written"] == (26 if _ON else 20) * 9  # 켬: 구역 26(상권 11곳), 끔: 구역 20(5곳)
        cur = await conn.execute("select area_id, count(*)::int as n from app.signals where target_date = '2099-01-03' and run = 'live' group by 1")
        got = {r["area_id"]: r["n"] for r in await cur.fetchall()}
        assert set(got) == set(ALL_AREA_IDS if _ON else AREA_IDS) and all(got[a] == 36 for a in AREA_IDS)
        res = await c.post("/api/internal/signals/recompute", json={"run": "live", "areas": ["changdong"], "date": "2099-01-03"}, headers=h)
        assert res.status_code == 200 and res.json()["cells_written"] == 36
        res = await c.post("/api/internal/signals/recompute", json={"run": "live", "areas": ["gangnam"]}, headers=h)
        assert res.status_code == 422


# ---------- QR·신고 0건 ----------


@needs_db
@pytest.mark.asyncio
async def test_new_zone_qr_and_zero_report_aggregates(monkeypatch):
    async with client_in_tx(monkeypatch, staff("ops")) as (c, conn):
        cur = await conn.execute("select id, qr_token from app.zones where area_id = any(%s) order by id", (list(NEW),))
        zones = await cur.fetchall()
        assert len(zones) == 12
        for z in zones:
            res = await c.get(f"/api/v1/public/zones/{z['qr_token']}")
            assert res.status_code == 200 and res.json()["zone_id"] == z["id"] and res.json()["accepting"] is True
        for zid in ("SD-1", "GR-4", "CD-2"):
            res = await c.get("/api/v1/reports", params={"zone": zid})
            assert res.status_code == 200 and res.json()["items"] == []
        res = await c.get("/api/v1/metrics/summary")
        assert res.status_code == 200
        res = await c.get("/api/v1/ops/status")
        assert res.status_code == 200
        col = res.json()["collector"]
        assert [x["area_id"] for x in col if x["source"] == "ppltn"] == list(AREA_IDS)


# ---------- 수집: 5곳·제한된 동시 호출·마감 ----------


@needs_db
@pytest.mark.asyncio
async def test_collect_reads_five_areas_in_order(monkeypatch):
    async with rollback_conn() as conn:

        @asynccontextmanager
        async def fake_tx(api_role: bool = True):  # noqa: ANN202
            yield conn

        monkeypatch.setattr(collect_service.db, "tx", fake_tx)
        areas, _states = await collect_service._read_state()
    assert [a["id"] for a in areas] == list(AREA_IDS)
    assert [a["place"] for a in areas] == ["성수카페거리", "건대입구역", "사당역", "가로수길", "창동 신경제 중심지"]
    assert collect_service.area_grids(areas) == [(61, 126), (60, 125), (61, 129)]


@pytest.mark.asyncio
async def test_limited_caps_concurrency_and_deadline():
    sem = asyncio.Semaphore(3)
    loop = asyncio.get_running_loop()
    running = peak = 0

    async def job(sec: float) -> str:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(sec)
        running -= 1
        return "ok"

    deadline = loop.time() + 5
    out = await asyncio.gather(*[collect_service._guard(collect_service._limited(sem, deadline, job(0.05))) for _ in range(10)])
    assert peak == 3 and all(r == ("ok", None) for r in out)
    deadline = loop.time() + 0.1
    out = await asyncio.gather(*[collect_service._guard(collect_service._limited(sem, deadline, job(1.0))) for _ in range(4)])
    assert all(r == (None, "deadline") for r in out)  # 마감이 지나면 끊고 '오류 코드'로(예외 없이)


def test_kma_pick_forecast_prefers_own_grid_when_fresh():
    t0 = datetime(2031, 1, 2, 2, 0, tzinfo=KST)
    rows = [
        {"nx": 61, "ny": 126, "base_time": t0, "fetched_at": t0, "rows": [1]},
        {"nx": 60, "ny": 125, "base_time": t0, "fetched_at": t0, "rows": [2]},
        {"nx": 61, "ny": 129, "base_time": t0 - timedelta(hours=3), "fetched_at": t0, "rows": [3]},
    ]
    own, stale = inputs.pick_forecast(rows, (60, 125)), inputs.pick_forecast(rows, (61, 129))
    assert own is not None and own["rows"] == [2]
    assert stale is not None and stale["rows"] in ([1], [2])  # 자기 격자가 늦으면 가장 최근 발표분
    assert inputs.pick_forecast(rows, None) is not None and inputs.pick_forecast([], (61, 126)) is None
