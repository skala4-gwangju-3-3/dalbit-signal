"""운영 상권 목록 — API가 상권 id를 고정해 쓰는 곳은 모두 여기를 본다(처음 2곳에서 5곳으로 늘렸다).

순서가 곧 화면 순서다(시연 기본 상권 성수가 맨 앞, DB의 is_demo_primary와 같다).
DB(app.areas)의 행과 같아야 한다: supabase/migrations/0090_seed.sql(성수·건대) + 0092_more_areas.sql(사당역·가로수길·창동).
계약: contracts/openapi.yaml components.schemas.AreaId.

달빛야장 6곳(yj-*)은 기능 스위치(환경 변수 YAJANG_AREAS > app.settings.features.yajang, 기본 꺼짐)가 켜져 있을 때만 보인다.
"지금 보이는 상권"은 `visible_ids()`가 돌려준다. 목록·신호·수집·재계산·신고 접수는 모두 이 함수를 거친다.
"""
from __future__ import annotations

import os
import time
from typing import Literal

AREA_IDS: tuple[str, ...] = ("seongsu-cafe", "kondae", "sadang", "garosu", "changdong")

# 달빛야장 6곳(2026년 9월 선정). 기능 스위치가 꺼져 있으면 어디에도 나오지 않는다.
YAJANG_IDS: tuple[str, ...] = ("yj-kondae-mat", "yj-sadang-orak", "yj-sadang1", "yj-serosu", "yj-changdong-st", "yj-sangbong")
ALL_AREA_IDS: tuple[str, ...] = AREA_IDS + YAJANG_IDS

# FastAPI 검증용(질의 값이 목록 밖이면 422). ALL_AREA_IDS와 같은 값이어야 한다(시험이 확인). 스위치가 꺼진 yj-*는 서비스 계층이 거른다.
AreaId = Literal[
    "seongsu-cafe", "kondae", "sadang", "garosu", "changdong",
    "yj-kondae-mat", "yj-sadang-orak", "yj-sadang1", "yj-serosu", "yj-changdong-st", "yj-sangbong",
]  # fmt: skip

# SQL 정렬용: order by array_position(%(area_order)s::text[], a.id). 스위치와 상관없이 전체 순서(기준 5곳이 앞).
AREA_ORDER: list[str] = list(ALL_AREA_IDS)

SWITCH_TTL_S = 60.0
_switch: dict[str, float | bool] = {"at": -1e9, "on": False}
_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")


def is_yajang(area_id: str) -> bool:
    return area_id in YAJANG_IDS


def _env_switch() -> bool | None:
    v = os.environ.get("YAJANG_AREAS")
    if v is None or not v.strip():
        return None
    t = v.strip().lower()
    return True if t in _TRUE else False if t in _FALSE else False  # 알 수 없는 값은 꺼짐


async def yajang_on() -> bool:
    """환경 변수 YAJANG_AREAS가 먼저, 없으면 settings.features.yajang(60초 캐시). 못 읽으면 꺼짐."""
    env = _env_switch()
    if env is not None:
        return env
    now = time.monotonic()
    if now - float(_switch["at"]) < SWITCH_TTL_S:
        return bool(_switch["on"])
    on = False
    try:
        from app.core import appsettings

        feats = await appsettings.get("features", {}) or {}
        on = isinstance(feats, dict) and feats.get("yajang") is True
    except Exception:  # noqa: BLE001 - 설정을 못 읽으면 새 6곳은 숨긴다
        on = False
    _switch["at"], _switch["on"] = now, on
    return on


def reset_switch_cache() -> None:
    _switch["at"] = -1e9


async def visible_ids() -> list[str]:
    """지금 보이는 상권 id(화면 순서). 꺼져 있으면 기준 5곳, 켜져 있으면 11곳."""
    return list(ALL_AREA_IDS if await yajang_on() else AREA_IDS)


async def is_visible(area_id: str) -> bool:
    return area_id in await visible_ids()


async def ensure_visible(area_id: str) -> None:
    """보이지 않는 상권(스위치 꺼진 yj-*)은 없는 상권과 똑같이 404."""
    if not await is_visible(area_id):
        from app.core.errors import ApiError

        raise ApiError(404, "NOT_FOUND")


def known(ids: list[str] | None, universe: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """주어진 id 중 보이는 상권만 순서대로. 비거나 하나도 없으면 전체. universe 기본은 기준 5곳(스위치 꺼짐과 같다)."""
    base = list(universe if universe is not None else AREA_IDS)
    want = set(ids or ())
    picked = [a for a in base if a in want]
    return picked or base


def known_strict(ids: list[str] | None, universe: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """`known` 과 같되 비거나 맞는 게 없으면 빈 목록(전체로 되돌리지 않는다). 직원의 맡은 상권을 거를 때 쓴다."""
    base = list(universe if universe is not None else AREA_IDS)
    want = set(ids or ())
    return [a for a in base if a in want]


async def known_visible(ids: list[str] | None) -> list[str]:
    return known(ids, await visible_ids())


async def known_visible_strict(ids: list[str] | None) -> list[str]:
    """`known_visible` 과 같되 비거나 맞는 게 없으면 빈 목록(L02). ops 가 아닌 직원이 맡은 상권만 볼 때 쓴다."""
    return known_strict(ids, await visible_ids())


def is_area(area_id: str) -> bool:
    """기준 5곳인가(스위치와 무관). 새 6곳까지 보려면 `is_visible`."""
    return area_id in AREA_IDS
