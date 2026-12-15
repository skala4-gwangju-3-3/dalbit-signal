"""외부 자료 수집(B-14). 5분마다 불린다.

- ppltn: 두 상권을 매번. citydata: 마지막 수집이 25분 이상 전일 때만. sdot: 주간 파일이라 항상 skipped.
- kma(S4): KMA_SERVICE_KEY가 있고 마지막 호출이 3시간 이상 전일 때만(하루 8회 이하). 실패해도 전체에 영향 없음.
- 외부 호출은 asyncio.gather로 동시에, 저장은 한 트랜잭션. `on conflict (area_id, kind, data_time) do nothing`.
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
from app.domain.collect import replay

log = logging.getLogger("dalbit.collect")

DEFAULT_SOURCES = ("ppltn", "citydata", "sdot", "kma")
CITYDATA_EVERY = timedelta(minutes=25)  # 30분 주기, 5분 호출 간격 여유
KMA_EVERY = timedelta(hours=3)  # 하루 8회
MAX_KMA_CALLS_PER_DAY = 8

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
    except seoul.SeoulError as e:
        return None, e.code
    except kma.KmaError as e:
        return None, e.code
    except Exception as e:  # noqa: BLE001 - 코드만 남긴다(본문·키 금지)
        return None, f"err_{type(e).__name__}"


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


async def _read_state() -> tuple[list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    async with db.tx() as conn:
        cur = await conn.execute(
            "select a.id, a.citydata_area_nm as place, extensions.st_y(a.center) as lat, extensions.st_x(a.center) as lng "
            "from app.areas a where a.id in ('seongsu-cafe','kondae') order by a.is_demo_primary desc, a.id"
        )
        areas = await cur.fetchall()
        cur = await conn.execute("select source, area_id, last_fetched_at, last_data_time, fail_streak from app.collector_state")
        states = {(r["source"], r["area_id"]): r for r in await cur.fetchall()}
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
    areas, states = await _read_state()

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

    async def _replay(kind: str, place: str) -> dict[str, Any]:
        if replay_err:
            raise seoul.SeoulError(replay_err)
        snap = replay.snapshot_for(records, kind, place, now)
        return snap

    for a in areas:
        for kind in ("ppltn", "citydata"):
            if kind not in want:
                continue
            if kind == "citydata":
                st = states.get(("citydata", a["id"]))
                if st and st["last_fetched_at"] and now - st["last_fetched_at"] < CITYDATA_EVERY:
                    skipped += 1
                    continue
            jobs.append((kind, a["id"], _replay(kind, a["place"]) if mode == "replay" else _fetch_live(kind, a["place"], client)))
    if "sdot" in want:
        skipped += 1  # 소음 센서는 주간 파일(적재 도구가 넣는다). 이 호출에서는 받지 않는다.

    kma_job: tuple[int, int] | None = None
    if "kma" in want:
        st = states.get(("kma", "-"))
        if mode == "replay" or not kma.service_key():
            skipped += 1
        elif not force_kma and st and st["last_fetched_at"] and now - st["last_fetched_at"] < KMA_EVERY:
            skipped += 1
        else:
            first = areas[0]  # 격자가 달라도 하루 8회를 지키려고 대표 상권(첫째) 한 곳만 부른다
            kma_job = kma.latlon_to_grid(float(first["lat"]), float(first["lng"]))
            jobs.append(("kma", "-", kma.fetch_forecast(kma_job[0], kma_job[1], now, client)))

    results: list[tuple[Any, str | None]] = list(await asyncio.gather(*[_guard(j[2]) for j in jobs])) if jobs else []
    if own_client is not None:
        await own_client.aclose()

    src_tag = "replay" if mode == "replay" else "server"
    async with db.tx() as conn:
        for (source, area_id, _), (res, err) in zip(jobs, results, strict=True):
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
            if source == "kma":
                rows = list(res)  # kma는 시각별 목록
                kma_cache.update({"fetched_at": now, "nx": kma_job[0] if kma_job else None, "ny": kma_job[1] if kma_job else None, "rows": rows})
                data_time = rows[0]["dt"] if rows else None
                if kma_job and rows:
                    await save_forecast(conn, kma_job[0], kma_job[1], now, rows, src_tag)
            else:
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
    return {"ok": ok, "failed": failed, "skipped": skipped, "took_ms": int((time.perf_counter() - t0) * 1000)}
