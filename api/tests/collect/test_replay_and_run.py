"""재생 모드 고르기·시각 옮기기, 수집 한 번(롤백되는 트랜잭션 안에서 실제 DB 표에 저장)."""
from __future__ import annotations

import json
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "signal"))
from _dbenv import needs_db, rollback_conn  # noqa: E402

from app.adapters import kma, seoul  # noqa: E402
from app.core.areas import _env_switch  # noqa: E402
from app.domain.collect import replay, service  # noqa: E402

KST = seoul.KST
SAMPLE = Path(__file__).resolve().parent / "data" / "replay_sample.jsonl"
FAR = datetime(2031, 1, 2, 3, 30, tzinfo=KST)  # 실제 자료와 겹치지 않는 먼 날짜


def test_replay_pick_latest_not_after_now_and_shift_whole_days():
    recs = replay.load(SAMPLE)
    rec, days = replay.pick(recs, "ppltn", "성수카페거리", FAR)
    assert rec["fetched_at"].startswith("2026-12-16T02:34")  # 03:30 이하 중 가장 늦은 줄(03:34는 아직 아님)
    assert days == (FAR.date() - datetime(2026, 12, 16).date()).days
    snap = replay.snapshot_for(recs, "ppltn", "성수카페거리", FAR)
    assert snap["fetched_at"] == FAR and snap["data_time"].date() == FAR.date()
    assert all(f["t"].startswith("2031-01-02") or f["t"].startswith("2031-01-03") for f in snap["fcst"])
    assert snap["data_time"].minute % 5 == 0  # 시각 눈금이 그대로
    assert snap["fcst"][0]["t"].endswith(":00+09:00")


def test_replay_wraps_to_previous_day_when_nothing_earlier():
    recs = replay.load(SAMPLE)
    now = datetime(2031, 1, 2, 0, 30, tzinfo=KST)
    rec, days = replay.pick(recs, "ppltn", "건대입구역", now)
    assert rec["fetched_at"].startswith("2026-12-16T03:34")  # 하루 전의 가장 늦은 줄
    snap = replay.snapshot_for(recs, "ppltn", "건대입구역", now)
    assert snap["data_time"].date() == datetime(2031, 1, 1).date()


def test_replay_weather_dt_shifted():
    snap = replay.snapshot_for(replay.load(SAMPLE), "citydata", "성수카페거리", FAR)
    w = snap["weather"]
    assert w["time"].startswith("2031-01-0") and all(f["dt"].startswith("2031-01-0") for f in w["fcst24"]) and len(w["fcst24"]) == 24


def test_replay_missing_file_and_place():
    with pytest.raises(seoul.SeoulError) as e:
        replay.load(Path("/nonexistent/replay.jsonl"))
    assert e.value.code == "replay_missing"
    with pytest.raises(seoul.SeoulError):
        replay.pick(replay.load(SAMPLE), "ppltn", "없는장소", FAR)


def test_due_sources_filters():
    assert service.due_sources(None) == ["ppltn", "citydata", "sdot", "kma"]
    assert service.due_sources(["citydata"]) == ["citydata"]


@pytest.fixture
def tx_patch(monkeypatch):  # noqa: ANN001, ANN201
    """service가 쓰는 db.tx를 롤백 연결로 바꾼다 → 실제 표(city_snapshots·collector_state)에 쓰되 끝에서 되돌린다."""
    holder = {}

    @asynccontextmanager
    async def fake_tx(api_role: bool = True):  # noqa: ANN202
        yield holder["conn"]

    monkeypatch.setattr(service.db, "tx", fake_tx)
    monkeypatch.delenv("KMA_SERVICE_KEY", raising=False)
    monkeypatch.delenv("DATA_MODE", raising=False)
    return holder


async def _state(conn, source, area):  # noqa: ANN001, ANN202
    cur = await conn.execute("select * from app.collector_state where source = %s and area_id = %s", (source, area))
    return await cur.fetchone()


@needs_db
@pytest.mark.asyncio
async def test_run_replay_writes_snapshots_and_state(tx_patch):
    async with rollback_conn() as conn:
        tx_patch["conn"] = conn
        await conn.execute("delete from app.collector_state")  # 운영 중인 수집 상태와 무관하게(롤백됨)
        res = await service.run(None, now=FAR, mode="replay", replay_path=SAMPLE)
        # ppltn 2 + citydata 2 / 건너뜀: 재생 자료에 없는 새 상권 3곳 × 2종 + sdot + kma
        assert (res["ok"], res["failed"], res["skipped"]) == (4, 0, 8)
        assert res["took_ms"] >= 0
        cur = await conn.execute(
            "select area_id, kind, source, data_time, fcst, weather is not null as has_w from app.city_snapshots where fetched_at = %s order by 1, 2", (FAR,)
        )
        rows = await cur.fetchall()
        assert [(r["area_id"], r["kind"], r["source"]) for r in rows] == [
            ("kondae", "citydata", "replay"), ("kondae", "ppltn", "replay"), ("seongsu-cafe", "citydata", "replay"), ("seongsu-cafe", "ppltn", "replay"),
        ]  # fmt: skip
        assert all(r["data_time"].year == 2031 and len(r["fcst"]) == 12 for r in rows)
        assert [r["has_w"] for r in rows] == [True, False, True, False]
        st = await _state(conn, "ppltn", "seongsu-cafe")
        assert st["fail_streak"] == 0 and st["last_fetched_at"] == FAR and st["last_error_code"] is None and st["last_data_time"].year == 2031
        # 1분 뒤 다시: 같은 줄 → 같은 data_time은 한 번만, citydata는 25분 안이라 건너뜀
        res2 = await service.run(None, now=FAR + timedelta(minutes=1), mode="replay", replay_path=SAMPLE)
        assert (res2["ok"], res2["failed"], res2["skipped"]) == (2, 0, 10)  # citydata 2(25분 안) + 새 상권 6 + sdot·kma
        cur = await conn.execute("select count(*)::int as n from app.city_snapshots where source = 'replay' and data_time >= '2031-01-01'")
        assert (await cur.fetchone())["n"] == 4
        # 30분 뒤: citydata가 다시 받아진다
        res3 = await service.run(["citydata"], now=FAR + timedelta(minutes=30), mode="replay", replay_path=SAMPLE)
        assert (res3["ok"], res3["failed"], res3["skipped"]) == (2, 0, 3)  # 새 상권 3곳은 재생 자료 없음


@needs_db
@pytest.mark.asyncio
async def test_run_replay_without_fixture_counts_failed(tx_patch):
    async with rollback_conn() as conn:
        tx_patch["conn"] = conn
        await conn.execute("delete from app.collector_state")  # 운영 중인 수집 상태와 무관하게(롤백됨)
        res = await service.run(["ppltn", "citydata"], now=FAR, mode="replay", replay_path=Path("/nonexistent.jsonl"))
        assert (res["ok"], res["failed"]) == (0, 10)  # 상권 5곳 × 2종, 파일이 없으면 모두 실패
        st = await _state(conn, "ppltn", "kondae")
        assert st["fail_streak"] == 1 and st["last_error_code"] == "replay_missing" and st["last_fetched_at"] is None


@needs_db
@pytest.mark.asyncio
async def test_run_live_partial_failure_and_fail_streak(tx_patch, monkeypatch):
    bodies = {(r["kind"], r["place"]): r["body"] for r in map(json.loads, SAMPLE.read_text(encoding="utf-8").splitlines())}

    async def fake_fetch(kind, place, client=None):  # noqa: ANN001, ANN202
        if (kind, place) == ("ppltn", "성수카페거리"):
            raise seoul.SeoulError("timeout")
        return bodies.get((kind, place)) or bodies[(kind, "성수카페거리")]  # 새 상권은 성수 응답 모양을 빌린다

    monkeypatch.setattr(seoul, "fetch", fake_fetch)
    async with rollback_conn() as conn:
        tx_patch["conn"] = conn
        await conn.execute("delete from app.collector_state")  # 운영 중인 수집 상태와 무관하게(롤백됨)
        res = await service.run(None, mode="live")
        assert (res["ok"], res["failed"]) == (9, 1) and res["skipped"] == 2  # 5곳 × 2종 중 성수 인구 1건 실패 / sdot, kma(키 없음)
        st = await _state(conn, "ppltn", "seongsu-cafe")
        assert st["fail_streak"] == 1 and st["last_error_code"] == "timeout"
        res = await service.run(["ppltn"], mode="live")
        st = await _state(conn, "ppltn", "seongsu-cafe")
        assert (res["ok"], res["failed"]) == (4, 1) and st["fail_streak"] == 2  # 연속 2회 → stale 판정 대상
        ok = await _state(conn, "ppltn", "kondae")
        assert ok["fail_streak"] == 0 and ok["last_error_code"] is None
        cd = await _state(conn, "citydata", "seongsu-cafe")  # 같은 data_time이 이미 적재돼 있어도 수집 상태는 갱신된다
        assert cd["fail_streak"] == 0 and cd["last_data_time"] is not None


@needs_db
@pytest.mark.asyncio
async def test_kma_at_most_every_three_hours_and_failure_isolated(tx_patch, monkeypatch):
    calls: list[tuple[int, int]] = []

    async def fake_forecast(nx, ny, now, client=None):  # noqa: ANN001, ANN202
        calls.append((nx, ny))
        return [{"dt": now, "temp": 3.0, "pop": 20}]

    monkeypatch.setattr(kma, "service_key", lambda: "k")
    monkeypatch.setattr(kma, "fetch_forecast", fake_forecast)
    async with rollback_conn() as conn:
        tx_patch["conn"] = conn
        await conn.execute("delete from app.collector_state")  # 운영 중인 수집 상태와 무관하게(롤백됨)
        res = await service.run(["kma"], now=FAR, mode="live")
        # 상권 5곳 → 격자 3개: 성수·건대·가로수길 (61,126), 사당역 (60,125), 창동 (61,129). 같은 격자는 한 번
        # (스위치 켬이면 상봉 격자 하나가 더해져 4개)
        n = 4 if _env_switch() is True else 3
        assert (res["ok"], res["failed"], res["skipped"]) == (n, 0, 0) and calls[:3] == [(61, 126), (60, 125), (61, 129)] and len(calls) == n
        res = await service.run(["kma"], now=FAR + timedelta(hours=2, minutes=55), mode="live")
        assert (res["ok"], res["skipped"]) == (0, 1) and len(calls) == n
        res = await service.run(["kma"], now=FAR + timedelta(hours=3), mode="live")
        assert res["ok"] == n and len(calls) == 2 * n

        async def boom(nx, ny, now, client=None):  # noqa: ANN001, ANN202
            raise kma.KmaError("timeout")

        monkeypatch.setattr(kma, "fetch_forecast", boom)
        res = await service.run(["kma", "ppltn"], now=FAR + timedelta(hours=6), mode="replay", replay_path=SAMPLE)  # 재생 모드는 kma 건너뜀
        assert res["failed"] == 0
        res = await service.run(["kma"], now=FAR + timedelta(hours=6), mode="live")
        assert (res["ok"], res["failed"]) == (0, n)  # 실패해도 예외 없이 결과로(격자 모두 실패)
        st = await _state(conn, "kma", "-")
        assert st["fail_streak"] == 1 and st["last_error_code"] == "timeout"


@needs_db
@pytest.mark.asyncio
async def test_kma_forecast_saved_once_per_base_time_and_visible_in_coverage(tx_patch, monkeypatch):
    """KMA 성공 → app.weather_forecasts에 저장(발표 시각당 한 줄), force_kma만 3시간 가드를 넘는다, 수집 기간 뷰에 kma가 나온다."""
    calls: list[int] = []

    async def fake_forecast(nx, ny, now, client=None):  # noqa: ANN001, ANN202
        calls.append(1)
        t = datetime(2031, 1, 2, 21, 0, tzinfo=KST)
        return [{"dt": t, "temp": 3.0, "pop": 20, "pty": 0, "sky": 1}, {"dt": t + timedelta(hours=1), "temp": 2.0, "pop": 70, "pty": 1}]

    monkeypatch.setattr(kma, "service_key", lambda: "k")
    monkeypatch.setattr(kma, "fetch_forecast", fake_forecast)
    async with rollback_conn() as conn:
        tx_patch["conn"] = conn
        await conn.execute("delete from app.collector_state")
        res = await service.run(["kma"], now=FAR, mode="live")
        n = 4 if _env_switch() is True else 3  # 켬이면 상봉 격자가 더해진다
        assert (res["ok"], res["failed"]) == (n, 0)
        cur = await conn.execute("select * from app.weather_forecasts where fetched_at = %s order by nx, ny", (FAR,))
        saved = await cur.fetchall()
        assert len(saved) == n and [(r["nx"], r["ny"]) for r in saved][:3] == [(60, 125), (61, 126), (61, 129)]  # 격자마다 한 줄
        row = saved[1]
        assert (row["nx"], row["ny"], row["source"]) == (61, 126, "server")
        assert row["base_time"] == datetime(2031, 1, 2, 2, 0, tzinfo=KST)  # FAR 03:30 → 02시 발표분
        assert row["rows"] == [
            {"dt": "2031-01-02T21:00+09:00", "temp": 3.0, "pop": 20, "pty": 0, "sky": 1},
            {"dt": "2031-01-02T22:00+09:00", "temp": 2.0, "pop": 70, "pty": 1},
        ]
        # 3시간 안에는 건너뛴다(저장도 없음). force_kma면 호출하지만 같은 발표분이라 줄이 늘지 않는다.
        res = await service.run(["kma"], now=FAR + timedelta(minutes=30), mode="live")
        assert (res["ok"], res["skipped"]) == (0, 1) and len(calls) == n
        res = await service.run(["kma"], now=FAR + timedelta(minutes=30), mode="live", force_kma=True)
        assert res["ok"] == n and len(calls) == 2 * n
        cur = await conn.execute("select count(*)::int as n from app.weather_forecasts where base_time = %s", (row["base_time"],))
        assert (await cur.fetchone())["n"] == n  # 격자(끔 3·켬 4) × 발표분 1
        cur = await conn.execute("select period_to, rows from app.v_data_coverage where source_id = 'kma'")
        cov = await cur.fetchone()
        assert cov is not None and cov["period_to"] >= FAR and cov["rows"] >= 1


@needs_db
@pytest.mark.asyncio
async def test_weather_forecasts_is_insert_select_only_for_api_role():
    async with rollback_conn() as conn:
        cur = await conn.execute(
            "select has_table_privilege('dalbit_api','app.weather_forecasts','select') s, has_table_privilege('dalbit_api','app.weather_forecasts','insert') i,"
            " has_table_privilege('dalbit_api','app.weather_forecasts','update') u, has_table_privilege('dalbit_api','app.weather_forecasts','delete') d,"
            " has_table_privilege('anon','app.weather_forecasts','select') a, has_table_privilege('authenticated','app.weather_forecasts','select') au,"
            " (select relrowsecurity from pg_class where oid = 'app.weather_forecasts'::regclass) rls"
        )
        assert dict(await cur.fetchone()) == {"s": True, "i": True, "u": False, "d": False, "a": False, "au": False, "rls": True}
