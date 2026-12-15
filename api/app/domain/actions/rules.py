"""예방 조치 규칙표(S1, 고정). 순수 함수.

- 15시 고정 신호가 노랑 이상이고 구역이 주택가 맞닿음이면 '야외석 22시 정리'.
- 빨강이면 추가로 '21시 30분 수거 1회 추가'와 '통행로 확보 확인'(주택가 인접 여부와 관계없이).
- 초록이면 할 일 없음.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ActionSpec:
    text: str
    due_time: str  # 'HH:MM'


OUTDOOR = ActionSpec("야외석 22시 정리", "22:00")
EXTRA_PICKUP = ActionSpec("21시 30분 수거 1회 추가", "21:30")
CLEAR_PATH = ActionSpec("통행로 확보 확인", "21:00")

PREVIEW_LEVEL = "yellow"
PREVIEW_HOUR = 22


def actions_for(level: str, adjacency: str) -> list[ActionSpec]:
    out: list[ActionSpec] = []
    if level in ("yellow", "red") and adjacency == "adjacent":
        out.append(OUTDOOR)
    if level == "red":
        out.extend([EXTRA_PICKUP, CLEAR_PATH])
    return out


def worst_signal(rows: list[dict]) -> dict | None:  # type: ignore[type-arg]
    """구역의 15시 신호 중 점수가 가장 높은 칸(같으면 이른 시각 순서 = 입력 순서 첫째)."""
    best = None
    for r in rows:
        if best is None or float(r["score"]) > float(best["score"]):
            best = r
    return best
