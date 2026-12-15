"""회로 차단기(프로세스 메모리). 60초 안 연속 실패 5회 → 60초 동안 AI 건너뜀."""
from __future__ import annotations

import time
from collections import deque

WINDOW_S = 60.0
THRESHOLD = 5
OPEN_S = 60.0

_state: dict[str, dict] = {}


def _s(name: str) -> dict:
    return _state.setdefault(name, {"fails": deque(), "open_until": 0.0})


def is_open(name: str = "jev", now: float | None = None) -> bool:
    return (now if now is not None else time.monotonic()) < _s(name)["open_until"]


def record_failure(name: str = "jev", now: float | None = None) -> None:
    t = now if now is not None else time.monotonic()
    s = _s(name)
    s["fails"].append(t)
    while s["fails"] and t - s["fails"][0] > WINDOW_S:
        s["fails"].popleft()
    if len(s["fails"]) >= THRESHOLD:
        s["open_until"] = t + OPEN_S
        s["fails"].clear()


def record_success(name: str = "jev") -> None:
    _s(name)["fails"].clear()  # '연속' 실패만 센다


def reset() -> None:
    _state.clear()
