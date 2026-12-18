"""신호 규칙 v1(순수 함수). 같은 입력이면 같은 출력이다(DB·시계·네트워크를 읽지 않는다).

점수 = (0.5·P + 0.3·R + 0.2·N) × W   (가중치는 settings 'signal')
- 자료 없는 축은 빼고 남은 가중치를 합 1로 다시 나눈다(소음 센서 0대면 소음 축이 빠진다).
- 등급: 40 미만 green, 40 이상 70 미만 yellow, 70 이상 red(반올림한 점수 기준, 화면에 보이는 값과 같다).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any

RULE_VERSION = "v1"
AXES = ("population", "residential", "noise")
WEEKDAY_KO = ("월", "화", "수", "목", "금", "토", "일")
LEVEL_KO = {"green": "초록", "yellow": "노랑", "red": "빨강"}
ADJACENCY_KO = {"adjacent": "맞닿음", "one_block": "한 블록", "apart": "떨어짐"}
PATTERN_TAG = "평소 패턴, 실시간 아님"
CONGEST_ORDER = ("여유", "보통", "약간 붐빔", "붐빔")

DEFAULT_CFG: dict[str, Any] = {
    "rule_version": "v1",
    "weights": {"population": 0.5, "residential": 0.3, "noise": 0.2},
    "thresholds": {"yellow": 40, "red": 70},
    "congest_score": {"여유": 10, "보통": 40, "약간 붐빔": 70, "붐빔": 100},
    "adjacency": {"adjacent": 1.0, "one_block": 0.6, "apart": 0.2},
    "late_boost": {"from_hour": 23, "factor": 1.2},
    "noise_db": {"low": 45, "high": 65},
    "weather": {"precip": 0.3, "rain_chance_min": 60, "below5": 0.5, "below10": 0.8},
    "hours": [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5],  # 서울시 야간경제 시간 18~06시
    "sensor_radius_m": 300,
}


def merged_cfg(raw: dict[str, Any] | None) -> dict[str, Any]:
    """settings 값 위에 빠진 키를 기본값으로 채운다."""
    cfg = copy.deepcopy(DEFAULT_CFG)
    for k, v in (raw or {}).items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def round1(x: float) -> float:
    """소수 첫째 자리 반올림(0.5는 올림)."""
    return float(Decimal(repr(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class WhatIf:
    congest: str | None = None
    temp_c: float | None = None
    precip: bool | None = None

    @property
    def active(self) -> bool:
        return self.congest is not None or self.temp_c is not None or self.precip is not None

    def as_json(self) -> dict[str, Any]:
        return {"congest": self.congest, "temp_c": self.temp_c, "precip": self.precip}


# ---- 축별 점수 ---------------------------------------------------------------
def congest_to_score(level: str, cfg: dict[str, Any]) -> float:
    return float(cfg["congest_score"][level])


def score_to_congest(score: float, cfg: dict[str, Any]) -> str:
    """점수에 가장 가까운 혼잡 단계 이름(평소 기준 중앙값을 말로 바꿀 때)."""
    table = cfg["congest_score"]
    return min(CONGEST_ORDER, key=lambda lv: (abs(table[lv] - score), table[lv]))


def weighted_median(counts: list[tuple[str, int]], cfg: dict[str, Any]) -> float | None:
    """[(혼잡 단계, 관측 횟수)] → 점수 중앙값. 관측이 없으면 None."""
    vals: list[float] = []
    for lvl, n in counts:
        if lvl in cfg["congest_score"]:
            vals.extend([congest_to_score(lvl, cfg)] * int(n))
    return float(median(vals)) if vals else None


def residential_score(ratio: float | None, adjacency: str, hour: int, cfg: dict[str, Any]) -> float | None:
    if ratio is None:
        return None
    base = 100.0 * min(float(ratio), 1.0) * float(cfg["adjacency"][adjacency])
    boost = cfg["late_boost"]
    if hour >= int(boost["from_hour"]) or hour < 6:
        base *= float(boost["factor"])
    return min(base, 100.0)


def noise_score(avg_db: float | None, cfg: dict[str, Any]) -> float | None:
    if avg_db is None:
        return None
    lo, hi = float(cfg["noise_db"]["low"]), float(cfg["noise_db"]["high"])
    if avg_db <= lo:
        return 0.0
    if avg_db >= hi:
        return 100.0
    return (avg_db - lo) / (hi - lo) * 100.0


def has_precip(precpt_type: str | None) -> bool:
    return precpt_type not in (None, "", "-", "없음")


def weather_multiplier(
    temp: float | None, precpt_type: str | None, rain_chance: float | None, cfg: dict[str, Any]
) -> tuple[float, str]:
    """(곱, 사람이 읽는 설명). 비·눈 또는 강수확률 ≥60% → 0.3, 5℃ 미만 0.5, 5~10℃ 미만 0.8, 그 밖 1.0."""
    w = cfg["weather"]
    if has_precip(precpt_type):
        return float(w["precip"]), "강수"
    if rain_chance is not None and rain_chance >= float(w["rain_chance_min"]):
        return float(w["precip"]), f"강수확률 {rain_chance:g}%"
    if temp is None:
        return 1.0, "날씨 자료 없음"
    if temp < 5:
        return float(w["below5"]), "5℃ 미만"
    if temp < 10:
        return float(w["below10"]), "5~10℃"
    return 1.0, "10℃ 이상"


def level_of(score: float, cfg: dict[str, Any]) -> str:
    t = cfg["thresholds"]
    if score >= float(t["red"]):
        return "red"
    if score >= float(t["yellow"]):
        return "yellow"
    return "green"


def combine(scores: dict[str, float | None], mult: float, cfg: dict[str, Any]) -> tuple[float, dict[str, float]]:
    """(점수 0~100, 축별 다시 나눈 가중치). 축이 하나도 없으면 (0, 모두 0)."""
    base = {a: float(cfg["weights"][a]) for a in AXES}
    used = {a: base[a] for a in AXES if scores.get(a) is not None}
    total = sum(used.values())
    if total <= 0:
        return 0.0, {a: 0.0 for a in AXES}
    weights = {a: (used[a] / total if a in used else 0.0) for a in AXES}
    raw = sum(weights[a] * float(scores[a] or 0.0) for a in used)
    return min(max(round1(raw * mult), 0.0), 100.0), weights


# ---- 근거 한 줄 ----------------------------------------------------------------
def make_reason(
    *,
    weekday: int,
    hour: int,
    level: str,
    score: float,
    basis: str,
    pop_label: str | None,
    typical_days: int | None,
    adjacency: str,
    has_ratio: bool,
    sensor_count: int,
    noise_db: float | None,
    weather_text: str,
    assumed: bool,
    pop_source: str | None = None,
) -> str:
    src = f"({pop_source} 값)" if pop_source else ""  # 빌려 쓰는 상권: 출처를 근거에 붙인다
    parts: list[str] = []
    if assumed:
        parts.append("가정값")
    parts.append(f"{WEEKDAY_KO[weekday]} {hour}시 {LEVEL_KO[level]}({score:g}점)")
    if assumed and pop_label and basis != "pattern":
        parts.append(f"인구 '{pop_label}'(가정값)" if basis == "forecast" else f"인구 '{pop_label}'{src}")
    elif basis == "pattern":
        parts.append(f"인구 '{pop_label}'({PATTERN_TAG})")
    elif basis == "forecast":
        parts.append(f"인구 '{pop_label}' 예측{src}")
    elif basis == "typical_weekday":
        parts.append(f"인구 '{pop_label}' 평소 기준{src}")
    elif basis == "typical_all":
        parts.append(f"인구 '{pop_label}' 모은 밤 {typical_days}일 평균{src}")
    else:
        parts.append("인구 자료 없음")
    parts.append(f"주택가 {ADJACENCY_KO[adjacency]}" if has_ratio else "주거 비율 자료 없음")
    if sensor_count > 0 and noise_db is not None:
        parts.append(f"소음 센서 {sensor_count}대 평균 {noise_db:.0f}dB")
    else:
        parts.append("소음 센서 없음")
    if weather_text:
        parts.append(weather_text)
    text = " · ".join(parts)
    return text if len(text) <= 160 else text[:159] + "…"
