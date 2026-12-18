"""신호 셀 계산(입력 자료 묶음 → 구역×시간 셀). 순수 함수 — DB는 `inputs.py`가 읽는다."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.domain.signal import rule_v1 as r

KST = timezone(timedelta(hours=9))


@dataclass(frozen=True)
class ZoneInfo:
    zone_id: str
    area_id: str
    name: str
    adjacency: str  # adjacent | one_block | apart
    ratio: float | None  # 주거 비율(area_coefficients). None=미계산
    sensor_id: str | None = None
    sensor_distance_m: int | None = None
    sensors_excluded: int = 0


@dataclass
class AreaInputs:
    area_id: str
    area_name: str
    latest: dict[str, Any] | None = None  # 최신 ppltn 스냅샷: fetched_at, data_time, source, fcst
    weather_snap: dict[str, Any] | None = None  # 최신 citydata 스냅샷(weather 포함)
    weather_stale: bool = False  # citydata 날씨가 신선도 기준(45분)을 넘었다 → 기상청 예보가 있으면 그쪽을 쓴다
    kma_forecast: dict[str, Any] | None = None  # 가장 최근 기상청 단기예보: {fetched_at, base_time, rows:[{dt,temp,pop,pty,sky}]}
    # 관측 횟수: {(밤 날짜, 시, 혼잡 단계): 횟수}
    history: dict[tuple[date, int, str], int] = field(default_factory=dict)
    last_fetched_at: datetime | None = None
    fail_streak: int = 0
    pop_mode: str = "live"  # live | borrowed | pattern (app.areas.pop_mode)
    pop_source_name: str | None = None  # borrowed: 값을 빌려 온 관측 장소 이름
    now: datetime | None = None  # 계산 시각. 이보다 앞선 칸(이미 지난 시각)은 그 시각 자료를 찾아 쓴다
    wx_past: list[dict[str, Any]] = field(default_factory=list)  # 최근 citydata 날씨 기록: [{data_time, temp, precpt_type}] (지난 칸용)
    kma_past: dict[datetime, dict[str, Any]] = field(default_factory=dict)  # 지난 기상청 발표분들의 시각별 값(최신 발표 우선)


@dataclass
class SignalInputs:
    cfg: dict[str, Any]
    areas: dict[str, AreaInputs]
    zones: list[ZoneInfo]
    # {(센서 id, 밤 요일 isodow, 시): (평균 dB, 표본 수)}
    noise: dict[tuple[str, int, int], tuple[float, int]] = field(default_factory=dict)


def night_date(now: datetime) -> date:
    """00~05시는 전날 밤에 속한다."""
    k = now.astimezone(KST)
    return (k - timedelta(hours=6)).date() if k.hour < 6 else k.date()


def target_datetime(target_date: date, hour: int) -> datetime:
    d = target_date + timedelta(days=1) if hour < 6 else target_date
    return datetime(d.year, d.month, d.day, hour, 0, tzinfo=KST)


def _parse_t(text: Any) -> datetime | None:
    from app.adapters import seoul

    try:
        return seoul.parse_kst(str(text))
    except (ValueError, TypeError):
        return None


# ---- 인구 축 ---------------------------------------------------------------------
def population_axis(
    area: AreaInputs, target_date: date, hour: int, cfg: dict[str, Any], what_if: r.WhatIf
) -> dict[str, Any]:
    """{score, label, basis, typical_days, input}. 순서: 가정 → 예측 → 같은 요일·시각 중앙값 → 모든 밤 중앙값 → 없음.

    평소 패턴(pop_mode=pattern)은 가정이 없으면 인구 없음(결측 경로)이다. 빌려 쓰는 상권은 같은 순서에 출처 이름만 입력 끝에 붙인다.
    """
    if area.pop_mode == "pattern":
        return _pattern_axis(area, target_date, hour, cfg, what_if)
    res = _live_axis(area, target_date, hour, cfg, what_if)
    if area.pop_mode == "borrowed" and area.pop_source_name and what_if.congest is None and res["basis"] != "none":
        res["input"] = f"{res['input']}({area.pop_source_name} 값)"
    return res


def _pattern_axis(area: AreaInputs, target_date: date, hour: int, cfg: dict[str, Any], what_if: r.WhatIf) -> dict[str, Any]:
    """평소 패턴 상권은 인구 축을 '실시간 인구 없음'으로 계산한다(리드 결정 12/18 18:50: 패턴 단계는 실시간과 같은 의미가 아니다).

    기존 결측 경로 그대로 → 인구 축을 빼고 주거·소음 비중을 다시 나눈다. 패턴은 pop_note 문장(pop.py)으로만 보인다. 사용자가 가정한 혼잡만 반영한다.
    """
    if what_if.congest is not None:
        return {"score": r.congest_to_score(what_if.congest, cfg), "label": what_if.congest, "basis": "forecast", "typical_days": None, "input": f"'{what_if.congest}'(가정값)"}
    return {"score": None, "label": None, "basis": "none", "typical_days": None, "input": "자료 없음"}


def _live_axis(
    area: AreaInputs, target_date: date, hour: int, cfg: dict[str, Any], what_if: r.WhatIf
) -> dict[str, Any]:
    if what_if.congest is not None:
        return {
            "score": r.congest_to_score(what_if.congest, cfg),
            "label": what_if.congest,
            "basis": "forecast",
            "typical_days": None,
            "input": f"'{what_if.congest}'(가정값)",
        }
    tdt = target_datetime(target_date, hour)
    if area.latest:
        for f in area.latest.get("fcst") or []:
            t = _parse_t(f.get("t"))
            if t is not None and t == tdt and f.get("lvl") in cfg["congest_score"]:
                return {
                    "score": r.congest_to_score(f["lvl"], cfg),
                    "label": f["lvl"],
                    "basis": "forecast",
                    "typical_days": None,
                    "input": f"'{f['lvl']}' 예측",
                }
    wd = target_date.weekday()
    same_wd: dict[str, int] = {}
    all_nights: dict[str, int] = {}
    days_wd: set[date] = set()
    days_all: set[date] = set()
    for (night, h, lvl), n in area.history.items():
        if h != hour:
            continue
        all_nights[lvl] = all_nights.get(lvl, 0) + n
        days_all.add(night)
        if night.weekday() == wd:
            same_wd[lvl] = same_wd.get(lvl, 0) + n
            days_wd.add(night)
    med = r.weighted_median(list(same_wd.items()), cfg)
    if med is not None:
        lab = r.score_to_congest(med, cfg)
        return {"score": med, "label": lab, "basis": "typical_weekday", "typical_days": len(days_wd), "input": f"'{lab}' 평소 기준(같은 요일 {len(days_wd)}일)"}
    med = r.weighted_median(list(all_nights.items()), cfg)
    if med is not None:
        lab = r.score_to_congest(med, cfg)
        return {"score": med, "label": lab, "basis": "typical_all", "typical_days": len(days_all), "input": f"'{lab}' 모은 밤 {len(days_all)}일 평균"}
    return {"score": None, "label": None, "basis": "none", "typical_days": None, "input": "자료 없음"}


# ---- 날씨 -------------------------------------------------------------------------
SRC_CITYDATA = "서울시 실시간"
SRC_KMA = "기상청 단기예보"
SRC_CITYDATA_PAST = "서울시 실시간(그 시각 기록)"
SRC_KMA_PAST = "기상청 단기예보(그 시각 발표분)"
SRC_NOW_INSTEAD = "지금 기온으로 대신"
PAST_SNAP_MAX_GAP = timedelta(minutes=45)
_KMA_PTY = {0: "없음", 1: "비", 2: "비/눈", 3: "눈", 4: "소나기"}
_KMA_SKY = {1: "맑음", 3: "구름많음", 4: "흐림"}


def _kma_hit(area: AreaInputs, tdt: datetime) -> dict[str, Any] | None:
    """가장 최근 기상청 예보에서 그 시각 한 줄 → citydata 예보와 같은 모양(temp·precpt_type·rain_chance·sky)."""
    for f in (area.kma_forecast or {}).get("rows") or []:
        t = _parse_t(f.get("dt"))
        if t is not None and t == tdt:
            pty, sky = f.get("pty"), f.get("sky")
            return {
                "temp": f.get("temp"),
                "precpt_type": _KMA_PTY.get(int(pty)) if pty is not None else None,
                "rain_chance": f.get("pop"),
                "sky": _KMA_SKY.get(int(sky)) if sky is not None else None,
            }
    return None


def _past_hit(area: AreaInputs, tdt: datetime) -> tuple[dict[str, Any], str] | None:
    """이미 지난 시각 칸: 그 시각 가까이(45분 이내) 저장해 둔 서울시 실시간 → 지난 기상청 발표분의 그 시각 값."""
    best: tuple[timedelta, dict[str, Any]] | None = None
    for s in area.wx_past:
        t = s.get("data_time")
        if t is None or s.get("temp") is None:
            continue
        gap = abs(t - tdt)
        if gap <= PAST_SNAP_MAX_GAP and (best is None or gap < best[0]):
            best = (gap, s)
    if best is not None:
        return {"temp": best[1]["temp"], "precpt_type": best[1].get("precpt_type"), "rain_chance": None, "sky": None}, SRC_CITYDATA_PAST
    f = area.kma_past.get(tdt)
    if f is not None and f.get("temp") is not None:
        pty, sky = f.get("pty"), f.get("sky")
        return {
            "temp": f.get("temp"),
            "precpt_type": _KMA_PTY.get(int(pty)) if pty is not None else None,
            "rain_chance": f.get("pop"),
            "sky": _KMA_SKY.get(int(sky)) if sky is not None else None,
        }, SRC_KMA_PAST
    return None


def weather_axis(area: AreaInputs, target_date: date, hour: int, cfg: dict[str, Any], what_if: r.WhatIf) -> dict[str, Any]:
    """{value, input, text}. 순서: 신선한 citydata 그 시각 예보 → 기상청 그 시각 예보 → (오래된) citydata 예보 → citydata 현재 날씨.

    어느 쪽을 썼는지는 input 끝에 '· 서울시 실시간' / '· 기상청 단기예보'로 남긴다. 가정값은 입력만 덮어쓴다.
    """
    tdt = target_datetime(target_date, hour)
    temp: float | None = None
    ptype: str | None = None
    chance: float | None = None
    sky: str | None = None
    w = (area.weather_snap or {}).get("weather") or {}
    cd_hit = None
    for f in w.get("fcst24") or []:
        t = _parse_t(f.get("dt"))
        if t is not None and t == tdt:
            cd_hit = f
            break
    kma_hit = _kma_hit(area, tdt)
    source: str | None = None
    past = area.now is not None and tdt < area.now
    past_hit = _past_hit(area, tdt) if past and cd_hit is None and kma_hit is None else None
    now_instead = False
    if past_hit is not None:
        hit, source = past_hit
    elif cd_hit is not None and not area.weather_stale:
        hit, source = cd_hit, SRC_CITYDATA
    elif kma_hit is not None:
        hit, source = kma_hit, SRC_KMA
    elif cd_hit is not None:
        hit, source = cd_hit, SRC_CITYDATA
    else:
        hit = None
        if w:
            source = SRC_NOW_INSTEAD if past else SRC_CITYDATA
            now_instead = past
    if hit is not None:
        temp, ptype, chance, sky = hit.get("temp"), hit.get("precpt_type"), hit.get("rain_chance"), hit.get("sky")
    elif w:
        temp, ptype = w.get("temp"), w.get("precpt_type")
    assumed = what_if.temp_c is not None or what_if.precip is not None
    if what_if.temp_c is not None:
        temp = what_if.temp_c
    if what_if.precip is not None:
        ptype = "비" if what_if.precip else "없음"
        if not what_if.precip:
            chance = 0
    val, why = r.weather_multiplier(temp, ptype, chance, cfg)
    tmp_txt = f"{temp:g}℃" if temp is not None else ""
    text = " ".join(x for x in (ptype if r.has_precip(ptype) else sky, tmp_txt) if x)
    lead = " ".join(x for x in (ptype if r.has_precip(ptype) else sky, tmp_txt) if x) or "날씨 자료 없음"
    inp = f"{lead}({why}){'(가정값)' if assumed else ''}" if (temp is not None or r.has_precip(ptype)) else why
    if source is not None and not (what_if.temp_c is not None and what_if.precip is not None):
        inp += f" · {source}"  # 지난 칸에 그 시각 자료가 없으면 '지금 기온으로 대신'. 둘 다 가정값이면 자료 출처는 의미가 없다
    return {"value": val, "input": inp, "text": text, "source": SRC_CITYDATA if now_instead else source}


# ---- 셀 ---------------------------------------------------------------------------
def noise_axis(zone: ZoneInfo, target_date: date, hour: int, noise: dict[tuple[str, int, int], tuple[float, int]]) -> dict[str, Any]:
    if zone.sensor_id is not None:
        hit = noise.get((zone.sensor_id, target_date.isoweekday(), hour))
        if hit is not None:
            avg = round(hit[0], 1)
            return {
                "db": avg,
                "basis": "weekly_file",
                "used": [{"id": zone.sensor_id, "distance_m": int(zone.sensor_distance_m or 0), "avg_db": avg}],
            }
    return {"db": None, "basis": "none", "used": []}


def compute_cell(
    zone: ZoneInfo,
    area: AreaInputs,
    target_date: date,
    hour: int,
    cfg: dict[str, Any],
    noise: dict[tuple[str, int, int], tuple[float, int]],
    what_if: r.WhatIf | None = None,
) -> dict[str, Any]:
    wi = what_if or r.WhatIf()
    pop = population_axis(area, target_date, hour, cfg, wi)
    res_score = r.residential_score(zone.ratio, zone.adjacency, hour, cfg)
    nz = noise_axis(zone, target_date, hour, noise)
    n_score = r.noise_score(nz["db"], cfg)
    wx = weather_axis(area, target_date, hour, cfg, wi)
    score, weights = r.combine({"population": pop["score"], "residential": res_score, "noise": n_score}, wx["value"], cfg)
    level = r.level_of(score, cfg)
    reason = r.make_reason(
        weekday=target_datetime(target_date, hour).weekday(),  # 0~5시는 다음 날 달력 요일(목요일 밤 2시 = 금 2시)
        hour=hour,
        level=level,
        score=score,
        basis=pop["basis"],
        pop_label=pop["label"],
        typical_days=pop["typical_days"],
        adjacency=zone.adjacency,
        has_ratio=res_score is not None,
        sensor_count=len(nz["used"]),
        noise_db=nz["db"],
        weather_text=wx["text"],
        assumed=wi.active,
        pop_source=area.pop_source_name if area.pop_mode == "borrowed" else None,
    )
    res_in = (
        f"주택가 {r.ADJACENCY_KO[zone.adjacency]} · 주거 비율 {zone.ratio:g}" if res_score is not None and zone.ratio is not None else "자료 없음"
    )
    return {
        "zone_id": zone.zone_id,
        "area_id": zone.area_id,
        "hour": hour,
        "level": level,
        "score": score,
        "components": {
            "population": {
                "score": None if pop["score"] is None else round(float(pop["score"]), 1),
                "weight": round(weights["population"], 4),
                "input": pop["input"],
                "congest": pop["label"],
            },
            "residential": {
                "score": None if res_score is None else round(res_score, 1),
                "weight": round(weights["residential"], 4),
                "input": res_in,
            },
            "noise": {
                "score": None if n_score is None else round(n_score, 1),
                "weight": round(weights["noise"], 4),
                "input": f"센서 1대 평균 {nz['db']:.0f}dB" if nz["db"] is not None else "센서 없음",
            },
        },
        "weather_multiplier": {"value": wx["value"], "input": wx["input"]},
        "reason": reason,
        "forecast_basis": pop["basis"],
        "typical_days": pop["typical_days"],
        "noise_basis": nz["basis"],
        "sensors_used": nz["used"],
        "sensors_excluded": zone.sensors_excluded,
        "fetched_at": area.latest["fetched_at"] if area.latest else None,
        "data_time": area.latest["data_time"] if area.latest else None,
    }


def compute_cells(
    inputs: SignalInputs, area_ids: list[str], target_date: date, what_if: r.WhatIf | None = None
) -> list[dict[str, Any]]:
    """구역 × 시간 셀(구역 id, 시 순서). 같은 입력 → 같은 출력."""
    hours = [int(h) for h in inputs.cfg["hours"]]
    cells: list[dict[str, Any]] = []
    for z in sorted(inputs.zones, key=lambda x: x.zone_id):
        if z.area_id not in area_ids or z.area_id not in inputs.areas:
            continue
        area = inputs.areas[z.area_id]
        for h in hours:
            cells.append(compute_cell(z, area, target_date, h, inputs.cfg, inputs.noise, what_if))
    return cells
