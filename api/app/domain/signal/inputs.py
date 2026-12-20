"""신호 계산에 필요한 자료를 DB에서 읽는다(읽기 전용). 문장 수가 곧 지연이라 필요한 만큼만 묶어 읽는다."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from psycopg import AsyncConnection

from app.adapters.kma import latlon_to_grid
from app.domain.collect.freshness import CITYDATA_WEATHER_STALE_AFTER
from app.domain.signal import pop
from app.domain.signal.engine import AreaInputs, SignalInputs, ZoneInfo, _parse_t

_ZONES_SQL = """
select z.id as zone_id, z.area_id, z.name, a.name as area_name, z.residential_adjacency::text as adjacency,
       extensions.st_y(a.center) as lat, extensions.st_x(a.center) as lng,
       c.residential_ratio::float as ratio, vs.sensor_id, vs.distance_m,
       (select count(*)::int from app.sdot_sensors s
         where s.excluded and extensions.st_dwithin(z.geom::extensions.geography, s.geom::extensions.geography, %(radius)s)) as sensors_excluded
  from app.zones z
  join app.areas a on a.id = z.area_id
  left join app.area_coefficients c on c.area_id = a.id
  left join app.v_zone_sensor vs on vs.zone_id = z.id
 where z.area_id = any(%(areas)s)
 order by z.id
"""

_LATEST_SQL = """
select distinct on (area_id, kind) area_id, kind, fetched_at, data_time, congest_lvl, fcst, weather, source
  from app.city_snapshots
 where area_id = any(%(areas)s)
 order by area_id, kind, data_time desc
"""

_HISTORY_SQL = """
select area_id,
       ((data_time at time zone 'Asia/Seoul') - interval '6 hours')::date as night,
       extract(hour from data_time at time zone 'Asia/Seoul')::int as hr,
       congest_lvl, count(*)::int as n
  from app.city_snapshots
 where area_id = any(%(areas)s) and kind = 'ppltn'
   and extract(hour from data_time at time zone 'Asia/Seoul')::int = any(%(hours)s)
   and source <> 'replay'  -- 재생(리허설) 자료는 '평소 값'에 섞지 않는다
 group by 1, 2, 3, 4
"""

# 격자마다 가장 최근 발표분(상권 5곳 → 격자 3개). 상권은 자기 격자를 쓰고, 자기 격자가 가장 최근 발표보다 늦으면 가장 최근 것을 쓴다.
_KMA_SQL = """
select distinct on (nx, ny) fetched_at, base_time, nx, ny, rows
  from app.weather_forecasts
 order by nx, ny, base_time desc, fetched_at desc
"""


def pick_forecast(rows: list[dict[str, Any]], grid: tuple[int, int] | None) -> dict[str, Any] | None:
    """상권 격자의 예보가 가장 최근 발표분과 같은 때면 그것을, 아니면(그 격자가 실패·누락) 가장 최근 발표분을 쓴다."""
    if not rows:
        return None
    newest = max(rows, key=lambda r: (r["base_time"], r["fetched_at"]))
    own = next((r for r in rows if grid is not None and (r["nx"], r["ny"]) == grid), None)
    return own if own is not None and own["base_time"] >= newest["base_time"] else newest


# 지난 시각 칸용: 최근 36시간 서울시 실시간 날씨 기록(기온·강수 형태만)과 지난 기상청 발표분 전부
_WX_PAST_SQL = """
select area_id, data_time, (weather->>'temp')::float as temp, weather->>'precpt_type' as precpt_type
  from app.city_snapshots
 where area_id = any(%(areas)s) and kind = 'citydata' and weather is not null
   and data_time >= %(since)s
"""

_KMA_PAST_SQL = """
select nx, ny, base_time, rows from app.weather_forecasts
 where base_time >= %(since)s - interval '1 day'
 order by base_time asc, fetched_at asc
"""

_STATE_SQL = "select area_id, last_fetched_at, fail_streak from app.collector_state where source = 'ppltn' and area_id = any(%(areas)s)"

_NOISE_SQL = """
select sensor_id,
       extract(isodow from ((hour_ts at time zone 'Asia/Seoul') - interval '6 hours'))::int as dow,
       extract(hour from hour_ts at time zone 'Asia/Seoul')::int as hr,
       avg(noise_avg)::float as avg_db, count(*)::int as n
  from app.sdot_hourly
 where sensor_id = any(%(sensors)s) and noise_avg is not null
 group by 1, 2, 3
"""


def kma_grid(lat: Any, lng: Any) -> tuple[int, int] | None:
    return None if lat is None or lng is None else latlon_to_grid(float(lat), float(lng))


async def load_inputs(
    conn: AsyncConnection[Any], area_ids: list[str], cfg: dict[str, Any], now: datetime | None = None
) -> SignalInputs:
    now = now or datetime.now(UTC)
    p = {"areas": area_ids, "radius": int(cfg.get("sensor_radius_m", 300)), "hours": [int(h) for h in cfg["hours"]]}
    cur = await conn.execute(_ZONES_SQL, p)
    zrows = await cur.fetchall()
    zones = [
        ZoneInfo(
            zone_id=z["zone_id"],
            area_id=z["area_id"],
            name=z["name"],
            adjacency=z["adjacency"],
            ratio=None if z["ratio"] is None else float(z["ratio"]),
            sensor_id=z["sensor_id"],
            sensor_distance_m=z["distance_m"],
            sensors_excluded=int(z["sensors_excluded"] or 0),
        )
        for z in zrows
    ]
    infos = await pop.load_pop_infos(conn, sorted({z["area_id"] for z in zrows}))  # 기존 5곳은 DB 없이 live(자기 자신)
    areas = {
        z["area_id"]: AreaInputs(
            area_id=z["area_id"], area_name=z["area_name"], pop_mode=infos[z["area_id"]].mode, pop_source_name=infos[z["area_id"]].source_name
        )
        for z in zrows
    }
    grids = {z["area_id"]: kma_grid(z["lat"], z["lng"]) for z in zrows}
    # 인구·날씨 스냅샷, 이력, 수집 상태는 '인구를 빌려 오는 상권 id'로 읽어 요청한 상권에 붙인다(live는 자기 자신 → 결과가 같다)
    users: dict[str, list[AreaInputs]] = {}
    for a in areas.values():
        src = infos[a.area_id].source_id
        if src is not None:
            users.setdefault(src, []).append(a)
    p["areas"] = sorted(users)
    cur = await conn.execute(_LATEST_SQL, p)
    for s in await cur.fetchall():
        for a in users.get(s["area_id"], []):
            if s["kind"] == "ppltn":
                a.latest = {"fetched_at": s["fetched_at"], "data_time": s["data_time"], "source": s["source"], "fcst": s["fcst"] or [], "lvl": s["congest_lvl"]}
            else:
                a.weather_snap = {"fetched_at": s["fetched_at"], "data_time": s["data_time"], "weather": s["weather"]}
    # 서울시 실시간 날씨가 없거나 45분을 넘었으면 가장 최근 기상청 예보로 대체. 어느 쪽을 쓸지는 engine.weather_axis가 고른다.
    cur = await conn.execute(_KMA_SQL)
    kma_rows = list(await cur.fetchall())
    for a in areas.values():
        f = pick_forecast(kma_rows, grids.get(a.area_id))
        a.kma_forecast = {"fetched_at": f["fetched_at"], "base_time": f["base_time"], "rows": f["rows"] or []} if f else None
        snap = a.weather_snap
        a.weather_stale = snap is None or not snap["weather"] or now - snap["fetched_at"] > CITYDATA_WEATHER_STALE_AFTER
    since = now - timedelta(hours=36)
    cur = await conn.execute(_WX_PAST_SQL, {"areas": p["areas"], "since": since})
    for w in await cur.fetchall():
        for a in users.get(w["area_id"], []):
            a.wx_past.append({"data_time": w["data_time"], "temp": w["temp"], "precpt_type": w["precpt_type"]})
    cur = await conn.execute(_KMA_PAST_SQL, {"since": since})
    past_rows = list(await cur.fetchall())
    have = {(q["nx"], q["ny"], q["base_time"]) for q in past_rows}
    for a in areas.values():
        a.now = now
        grid = grids.get(a.area_id)
        for pr in past_rows:  # 오래된 발표분부터 덮어써 최신 발표분이 남는다. 상권 격자 우선, 없으면 다른 격자
            if grid is not None and (pr["nx"], pr["ny"]) != grid and (*grid, pr["base_time"]) in have:
                continue
            for f in pr["rows"] or []:
                t = _parse_t(f.get("dt"))
                if t is not None and t < now:
                    a.kma_past[t] = f
    cur = await conn.execute(_HISTORY_SQL, p)
    for h in await cur.fetchall():
        for a in users.get(h["area_id"], []):
            a.history[(h["night"], h["hr"], h["congest_lvl"])] = h["n"]
    cur = await conn.execute(_STATE_SQL, p)
    for st in await cur.fetchall():
        for a in users.get(st["area_id"], []):
            a.last_fetched_at, a.fail_streak = st["last_fetched_at"], int(st["fail_streak"])
    noise: dict[tuple[str, int, int], tuple[float, int]] = {}
    sensors = sorted({z.sensor_id for z in zones if z.sensor_id})
    if sensors:
        cur = await conn.execute(_NOISE_SQL, {"sensors": sensors})
        for n in await cur.fetchall():
            noise[(n["sensor_id"], n["dow"], n["hr"])] = (float(n["avg_db"]), int(n["n"]))
    # 같은 상권의 마지막 수집 시각은 (상태 표, 스냅샷) 중 늦은 쪽
    for a in areas.values():
        if a.latest is not None and (a.last_fetched_at is None or a.latest["fetched_at"] > a.last_fetched_at):
            a.last_fetched_at = a.latest["fetched_at"]
    return SignalInputs(cfg=cfg, areas=areas, zones=zones, noise=noise)


_FRESH_SQL = """
select s.fetched_at as snap_fetched_at, s.data_time, s.source, cs.last_fetched_at, coalesce(cs.fail_streak, 0) as fail_streak
  from (select 1) x
  left join lateral (select fetched_at, data_time, source from app.city_snapshots
                      where area_id = %(a)s and kind = 'ppltn' order by data_time desc limit 1) s on true
  left join app.collector_state cs on cs.source = 'ppltn' and cs.area_id = %(a)s
"""


async def load_freshness_parts(conn: AsyncConnection[Any], area_id: str) -> dict[str, Any]:
    """(마지막 수집 시각, 자료 기준 시각, 연속 실패, 마지막 자료 출처) — 저장된 신호를 읽을 때 신선도 계산용."""
    info = await pop.load_pop_info(conn, area_id)
    if info.source_id is None:  # 평소 패턴: 실시간 수집이 없다
        return {"last_fetched_at": None, "data_time": None, "fail_streak": 0, "source": None}
    cur = await conn.execute(_FRESH_SQL, {"a": info.source_id})
    r = await cur.fetchone()
    assert r is not None
    last: datetime | None = r["last_fetched_at"]
    snap: datetime | None = r["snap_fetched_at"]
    if snap is not None and (last is None or snap > last):
        last = snap
    return {"last_fetched_at": last, "data_time": r["data_time"], "fail_streak": int(r["fail_streak"]), "source": r["source"]}


async def load_area_names(conn: AsyncConnection[Any], area_id: str) -> tuple[str, list[dict[str, str]]] | None:
    cur = await conn.execute(
        "select a.name as area_name, z.id as zone_id, z.name as zone_name from app.areas a left join app.zones z on z.area_id = a.id "
        "where a.id = %s order by z.id",
        (area_id,),
    )
    rows = await cur.fetchall()
    if not rows:
        return None
    return rows[0]["area_name"], [{"id": r["zone_id"], "name": r["zone_name"]} for r in rows if r["zone_id"]]


def parse_date(text: str | None, default: date) -> date:
    return date.fromisoformat(text) if text else default
