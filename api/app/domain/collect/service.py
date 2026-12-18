"""외부 자료 수집(B-14). 5분마다 불린다.

- ppltn: 운영 상권(app/core/areas.py, 5곳)을 매번. citydata: 마지막 수집이 25분 이상 전일 때만. sdot: 주간 파일이라 항상 skipped.
- kma: KMA_SERVICE_KEY가 있고 마지막 호출이 3시간 이상 전일 때만. 상권 중심의 기상청 격자마다 한 번(5곳 → 격자 3개,
  하루 3×8=24회, 개발계정 한도 10,000회). 실패해도 전체에 영향 없음.
- 외부 호출은 제한된 동시 호출(COLLECT_CONCURRENCY)로, 전체 마감(COLLECT_DEADLINE_S, pg_cron 타임아웃 25초보다 짧게) 안에서만.
  저장은 한 트랜잭션. `on conflict (area_id, kind, data_time) do nothing`.
- DATA_MODE=replay(환경 변수, 없으면 settings 'data_mode', 기본 live)면 외부 대신 재생 자료를 source='replay'로 저장한다.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters import kma, seoul
from app.core import appsettings, db
from app.core.areas import YAJANG_IDS, visible_ids
from app.domain.collect import replay

log = logging.getLogger("dalbit.collect")

DEFAULT_SOURCES = ("ppltn", "citydata", "sdot", "kma")
CITYDATA_EVERY = timedelta(minutes=25)  # 30분 주기, 5분 호출 간격 여유
KMA_EVERY = timedelta(hours=3)  # 격자마다 하루 8회
MAX_KMA_CALLS_PER_DAY = 8  # 격자 하나당
COLLECT_CONCURRENCY = 10  # 서울시·기상청에 한꺼번에 거는 호출 수 상한(5곳 ppltn+citydata 10건이 한 번에)
COLLECT_DEADLINE_S = 20.0  # 외부 호출 전체 마감. pg_cron 호출 타임아웃(25초) 안에 저장까지 끝내려고

# 가장 최근 기상청 예보(프로세스 안 메모리). 서버리스라 곧 사라지므로 기준은 DB의 app.weather_forecasts(0007)다.
kma_cache: dict[str, Any] = {"fetched_at": None, "nx": None, "ny": None, "rows": []}


async def data_mode() -> str:
    env = os.environ.get("DATA_MODE")
    if env:
        return "replay" if env.strip().lower() == "replay" else "live"
    try:
        v = await appsettings.get("data_mode")
    except Exception:  # noqa: BLE001 - 설정을 못 읽어도 수집은 live로 간다
        v = None
    if isinstance(v, dict):
        v = v.get("mode")
    return "replay" if isinstance(v, str) and v.strip().lower() == "replay" else "live"


def due_sources(requested: list[str] | None) -> list[str]:
    return [s for s in DEFAULT_SOURCES if requested is None or s in requested]


async def _fetch_live(kind: str, place: str, client: Any) -> dict[str, Any]:
    now = datetime.now(seoul.KST)
    body = await seoul.fetch(kind, place, client)
    return seoul.parse(kind, body, now)


async def _guard(coro: Any) -> tuple[Any, str | None]:
    """한 건의 실패가 다른 건을 막지 않게 (결과, 오류코드)로 바꾼다."""
    try:
        return await coro, None
    except TimeoutError:
        return None, "deadline"
    except seoul.SeoulError as e:
        return None, e.code
    except kma.KmaError as e:
        return None, e.code
    except Exception as e:  # noqa: BLE001 - 코드만 남긴다(본문·키 금지)
        return None, f"err_{type(e).__name__}"


async def _limited(sem: asyncio.Semaphore, deadline: float, coro: Any) -> Any:
    """동시 호출 상한 안에서, 전체 마감까지 남은 시간만큼만 기다린다. 마감이 지나면 부르지 않는다."""
    async with sem:
        left = deadline - asyncio.get_running_loop().time()
        if left <= 0:
            coro.close()
            raise TimeoutError
        return await asyncio.wait_for(coro, left)


def area_grids(areas: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """상권 중심의 기상청 격자(중복 없이, 상권 순서대로)."""
    out: list[tuple[int, int]] = []
    for a in areas:
        g = kma.latlon_to_grid(float(a["lat"]), float(a["lng"]))
        if g not in out:
            out.append(g)
    return out


def forecast_rows_json(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """시각별 예보를 JSON 저장형으로: dt는 KST ISO 문자열, 없는 값은 뺀다."""
    out: list[dict[str, Any]] = []
    for r in rows:
        item: dict[str, Any] = {"dt": r["dt"].astimezone(seoul.KST).isoformat(timespec="minutes")}
        item.update({k: r[k] for k in ("temp", "pop", "pty", "sky") if r.get(k) is not None})
        out.append(item)
    return out


def forecast_base_time(now: datetime) -> datetime:
    """기상청 발표 시각(KST). 같은 발표분은 (nx, ny, base_time)으로 한 줄만 남는다."""
    d, t = kma.base_datetime(now)
    return datetime.strptime(f"{d}{t}", "%Y%m%d%H%M").replace(tzinfo=seoul.KST)


async def save_forecast(conn: Any, nx: int, ny: int, now: datetime, rows: list[dict[str, Any]], source: str = "server") -> None:
    await conn.execute(
        "insert into app.weather_forecasts (fetched_at, base_time, nx, ny, rows, source) values (%s,%s,%s,%s,%s,%s) "
        "on conflict (nx, ny, base_time) do nothing",
        (now, forecast_base_time(now), nx, ny, Jsonb(forecast_rows_json(rows)), source),
    )


async def _read_state_grids() -> tuple[list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]], list[dict[str, Any]]]:
    """(서울시를 부를 상권, 수집 상태, 기상청 격자용 상권). 서울시 실시간 장소가 있는 상권(자기 자신)만 부른다 — 새 6곳은 빌려 쓰거나 평소 패턴이라 호출하지 않는다."""
    ids = await visible_ids()  # 스위치 꺼짐이면 새 6곳은 수집·격자에서 모두 빠진다
    async with db.tx() as conn:
        cur = await conn.execute(
            "select a.id, a.citydata_area_nm as place, extensions.st_y(a.center) as lat, extensions.st_x(a.center) as lng "
            "from app.areas a where a.id = any(%(ids)s) order by array_position(%(ids)s::text[], a.id)",
            {"ids": ids},
        )
        grid_areas = [a for a in await cur.fetchall() if a["lat"] is not None and a["lng"] is not None]
        areas = [a for a in grid_areas if a["place"] is not None and a["id"] not in YAJANG_IDS]
        cur = await conn.execute("select source, area_id, last_fetched_at, last_data_time, fail_streak from app.collector_state")
        states = {(r["source"], r["area_id"]): r for r in await cur.fetchall()}
    return areas, states, grid_areas


async def _read_state() -> tuple[list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    """(서울시를 부를 상권, 수집 상태). 격자용 상권이 더 필요하면 _read_state_grids."""
    areas, states, _grids = await _read_state_grids()
    return areas, states


async def run(
    sources: list[str] | None = None,
    *,
    now: datetime | None = None,
    mode: str | None = None,
    replay_path: Path | None = None,
    client: Any = None,
    force_kma: bool = False,
) -> dict[str, int]:
    """수집 한 번. 반환 {ok, failed, skipped, took_ms}. force_kma=True면 기상청 3시간 가드를 이번 한 번만 건너뛴다(최초 채우기 도구용)."""
    t0 = time.perf_counter()
    now = now or datetime.now(seoul.KST)
    mode = mode or await data_mode()
    want = due_sources(sources)
    areas, states, grid_areas = await _read_state_grids()

    ok = failed = skipped = 0
    # (source, area_id, coroutine)
    jobs: list[tuple[str, str, Any]] = []
    own_client = None
    if mode == "live" and client is None and ("ppltn" in want or "citydata" in want or "kma" in want):
        import httpx

        own_client = client = httpx.AsyncClient(timeout=seoul.TIMEOUT_S)
    records: list[dict[str, Any]] = []
    replay_err: str | None = None
    if mode == "replay" and ("ppltn" in want or "citydata" in want):
        try:
            records = replay.load(replay_path or replay.default_path())
        except seoul.SeoulError as e:
            replay_err = e.code

    replay_places = {(r.get("kind"), r.get("place")) for r in records}

    async def _replay(kind: str, place: str) -> dict[str, Any]:
        if replay_err:
            raise seoul.SeoulError(replay_err)
        snap = replay.snapshot_for(records, kind, place, now)
        return snap

    for kind in ("ppltn", "citydata"):  # 인구를 먼저 건다(신호의 주 입력)
        for a in areas:
            if kind not in want:
                continue
            if kind == "citydata":
                st = states.get(("citydata", a["id"]))
                if st and st["last_fetched_at"] and now - st["last_fetched_at"] < CITYDATA_EVERY:
                    skipped += 1
                    continue
            if mode == "replay" and not replay_err and (kind, a["place"]) not in replay_places:
                skipped += 1  # 재생 자료에 없는 상권(나중에 더한 상권)은 실패가 아니라 '자료 없음'
                continue
            jobs.append((kind, a["id"], _replay(kind, a["place"]) if mode == "replay" else _fetch_live(kind, a["place"], client)))
    if "sdot" in want:
        skipped += 1  # 소음 센서는 주간 파일(적재 도구가 넣는다). 이 호출에서는 받지 않는다.

    kma_grids: list[tuple[int, int]] = []
    if "kma" in want:
        st = states.get(("kma", "-"))
        if mode == "replay" or not kma.service_key():
            skipped += 1
        elif not force_kma and st and st["last_fetched_at"] and now - st["last_fetched_at"] < KMA_EVERY:
            skipped += 1
        else:
            kma_grids = area_grids(grid_areas)  # 상권마다 맞는 격자(같은 격자는 한 번)
            for nx, ny in kma_grids:
                jobs.append(("kma", f"{nx},{ny}", kma.fetch_forecast(nx, ny, now, client)))

    sem = asyncio.Semaphore(COLLECT_CONCURRENCY)
    deadline = asyncio.get_running_loop().time() + COLLECT_DEADLINE_S
    results: list[tuple[Any, str | None]] = (
        list(await asyncio.gather(*[_guard(_limited(sem, deadline, j[2])) for j in jobs])) if jobs else []
    )
    if own_client is not None:
        await own_client.aclose()

    src_tag = "replay" if mode == "replay" else "server"
    kma_ok_time: Any = None
    kma_ok = kma_err = 0
    kma_last_err: str | None = None
    async with db.tx() as conn:
        for (source, area_id, _), (res, err) in zip(jobs, results, strict=True):
            if source == "kma":  # 격자별 결과는 모아서 상태 한 줄('kma','-')로 남긴다
                if err is not None or res is None:
                    failed += 1
                    kma_err += 1
                    kma_last_err = err
                    log.warning("collect fail source=kma grid=%s code=%s", area_id, err)
                    continue
                ok += 1
                kma_ok += 1
                rows = list(res)  # kma는 시각별 목록
                nx, ny = (int(v) for v in area_id.split(","))
                if kma_ok == 1:
                    kma_cache.update({"fetched_at": now, "nx": nx, "ny": ny, "rows": rows})
                if rows:
                    kma_ok_time = kma_ok_time or rows[0]["dt"]
                    await save_forecast(conn, nx, ny, now, rows, src_tag)
                continue
            if err is not None or res is None:
                failed += 1
                log.warning("collect fail source=%s area=%s code=%s", source, area_id, err)
                await conn.execute(
                    "insert into app.collector_state (source, area_id, fail_streak, last_error_code) values (%s, %s, 1, %s) "
                    "on conflict (source, area_id) do update set fail_streak = app.collector_state.fail_streak + 1, "
                    "last_error_code = excluded.last_error_code",
                    (source, area_id, err),
                )
                continue
            ok += 1
            data_time = res["data_time"]
            await conn.execute(
                "insert into app.city_snapshots (area_id, kind, fetched_at, data_time, congest_lvl, ppltn_min, ppltn_max, resnt_rate,"
                " fcst, weather, source) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (area_id, kind, data_time) do nothing",
                (
                    area_id,
                    source,
                    res["fetched_at"],
                    data_time,
                    res["congest_lvl"],
                    res["ppltn_min"],
                    res["ppltn_max"],
                    res["resnt_rate"],
                    Jsonb(res["fcst"]),
                    Jsonb(res["weather"]) if res["weather"] is not None else None,
                    src_tag,
                ),
            )
            await conn.execute(
                "insert into app.collector_state (source, area_id, last_fetched_at, last_data_time, fail_streak, last_error_code) "
                "values (%s, %s, %s, %s, 0, null) on conflict (source, area_id) do update set "
                "last_fetched_at = excluded.last_fetched_at, last_data_time = excluded.last_data_time, fail_streak = 0, last_error_code = null",
                (source, area_id, now, data_time),
            )
        if kma_grids and (kma_ok or kma_err):
            if kma_ok:  # 격자 하나라도 받았으면 성공으로 본다(3시간 가드도 함께 돈다)
                await conn.execute(
                    "insert into app.collector_state (source, area_id, last_fetched_at, last_data_time, fail_streak, last_error_code) "
                    "values ('kma', '-', %s, %s, 0, null) on conflict (source, area_id) do update set "
                    "last_fetched_at = excluded.last_fetched_at, last_data_time = excluded.last_data_time, fail_streak = 0, last_error_code = null",
                    (now, kma_ok_time),
                )
            else:
                await conn.execute(
                    "insert into app.collector_state (source, area_id, fail_streak, last_error_code) values ('kma', '-', 1, %s) "
                    "on conflict (source, area_id) do update set fail_streak = app.collector_state.fail_streak + 1, "
                    "last_error_code = excluded.last_error_code",
                    (kma_last_err,),
                )
    return {"ok": ok, "failed": failed, "skipped": skipped, "took_ms": int((time.perf_counter() - t0) * 1000)}
