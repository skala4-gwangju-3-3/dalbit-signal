"""운영 상권 목록 — API가 상권 id를 고정해 쓰는 곳은 모두 여기를 본다(처음 2곳에서 5곳으로 늘렸다).

순서가 곧 화면 순서다(시연 기본 상권 성수가 맨 앞, DB의 is_demo_primary와 같다).
DB(app.areas)의 행과 같아야 한다: supabase/migrations/0090_seed.sql(성수·건대) + 0092_more_areas.sql(사당역·가로수길·창동).
계약: contracts/openapi.yaml components.schemas.AreaId.
"""
from __future__ import annotations

from typing import Literal

AREA_IDS: tuple[str, ...] = ("seongsu-cafe", "kondae", "sadang", "garosu", "changdong")

# FastAPI 검증용(질의 값이 목록 밖이면 422). AREA_IDS와 같은 값이어야 한다(시험이 확인).
AreaId = Literal["seongsu-cafe", "kondae", "sadang", "garosu", "changdong"]

# SQL 정렬용: order by array_position(%(area_order)s::text[], a.id)
AREA_ORDER: list[str] = list(AREA_IDS)


def is_area(area_id: str) -> bool:
    return area_id in AREA_IDS


def known(ids: list[str] | None) -> list[str]:
    """주어진 id 중 운영 상권만 AREA_IDS 순서로. 비거나 하나도 없으면 전체."""
    want = set(ids or ())
    picked = [a for a in AREA_IDS if a in want]
    return picked or list(AREA_IDS)
