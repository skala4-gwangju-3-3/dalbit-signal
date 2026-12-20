"""회로 차단기(프로세스 메모리). 60초 안 연속 실패 5회 → 60초 동안 AI 건너뜀.

세는 실패는 provider 쪽 장애(5xx·시간 초과)뿐이다. 시민 글로 만들 수 있는 실패(스키마·검증·4xx·429)나 우리 쪽 풀 대기는 세지 않는다
(그렇지 않으면 한 사람이 공용 차단기를 열어 모두의 AI 를 끈다)."""
from __future__ import annotations

import time
from collections import deque

WINDOW_S = 60.0
THRESHOLD = 5
OPEN_S = 60.0
COUNTED_CODES = ("timeout", "http_5xx")  # 차단기에 세는 AiCallError.code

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
