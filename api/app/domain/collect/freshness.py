"""신선도 판정(SPEC 6-2). 순수 함수."""
from __future__ import annotations

from datetime import datetime, timedelta

STALE_AFTER = timedelta(minutes=10)
STALE_FAIL_STREAK = 2
CITYDATA_WEATHER_STALE_AFTER = timedelta(minutes=45)  # 운영 화면 STALE_MIN['citydata']와 같은 기준. 넘으면 신호 날씨는 기상청 예보로 대체(S4)


def freshness(
    *,
    mode: str,
    last_fetched_at: datetime | None,
    fail_streak: int,
    latest_source: str | None,
    now: datetime,
) -> str:
    """fresh | stale | replay | missing.

    replay: 재생 모드이거나 가장 최근 자료가 재생분. missing: 자료 없음.
    stale: 연속 실패 2회 이상이거나 마지막 수집이 10분 넘음(직전 수집분으로 계산).
    """
    if mode == "replay" or latest_source == "replay":
        return "replay"
    if last_fetched_at is None:
        return "missing"
    if fail_streak >= STALE_FAIL_STREAK or now - last_fetched_at > STALE_AFTER:
        return "stale"
    return "fresh"
