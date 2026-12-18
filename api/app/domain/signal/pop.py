"""인구 축의 출처(pop_mode): live(자기 실시간) · borrowed(가까운 관측 장소 값) · pattern(11월 생활인구 평소 패턴).

기존 5곳은 항상 live라서 DB를 읽지 않는다(스위치가 꺼져 있어도, 아직 열이 없는 DB에서도 같은 동작).
새 6곳(yj-*)만 app.areas.pop_mode·pop_source_area_id를 읽는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg import AsyncConnection

from app.core.areas import YAJANG_IDS

KST = timezone(timedelta(hours=9))
LIVE, BORROWED, PATTERN = "live", "borrowed", "pattern"
MODES = (LIVE, BORROWED, PATTERN)

NOTE_PATTERN = (
    "서울시 실시간 인구 121곳에 이 골목이 없고 가까운 유동인구 센서도 없어요. "
    "그래서 11월 생활인구로 같은 요일·같은 시간의 평소 수준을 보여 드려요."
)


# 평소 패턴 단계 → 상대 수준 문장(리드 결정 18:50: 실시간과 같은 단계 이름을 쓰지 않는다). 낮 시간·검증 밖(03~05시)은 문장을 붙이지 않는다.
LEVEL_PHRASE = {"여유": "한산한 편", "보통": "보통", "약간 붐빔": "붐비는 편", "붐빔": "붐비는 편"}
PATTERN_HOURS = (18, 19, 20, 21, 22, 23, 0, 1, 2)  # D2가 밤 문턱을 정하고 실시간과 견준 시각


def pattern_sentence(level: str | None) -> str:
    phrase = LEVEL_PHRASE.get(level or "")
    return f" 이 동네 안에서 이 시간대는 평소 {phrase}이에요." if phrase else ""


def note_borrowed(source_name: str) -> str:
    return f"서울시는 골목 단위 실시간 인구를 주지 않아요. 가장 가까운 관측 장소 {source_name}의 값을 써요."


@dataclass(frozen=True)
class PopInfo:
    mode: str = LIVE
    source_id: str | None = None  # 인구 스냅샷을 읽을 상권 id(live=자기 자신, borrowed=빌려 오는 상권, pattern=None)
    source_name: str | None = None  # borrowed일 때만(화면 '○○ 값')

    def note_for(self, level: str | None = None) -> str | None:
        """level = 지금 요일·시각의 평소 패턴 단계(pattern만 쓴다)."""
        if self.mode == BORROWED:
            return note_borrowed(self.source_name or "가까운 관측 장소")
        if self.mode == PATTERN:
            return NOTE_PATTERN + pattern_sentence(level)
        return None

    @property
    def note(self) -> str | None:
        return self.note_for()

    def fields(self, level: str | None = None) -> dict[str, Any]:
        """응답 세 필드(계약 PopMode·pop_source_name·pop_note)."""
        return {"pop_mode": self.mode, "pop_source_name": self.source_name if self.mode == BORROWED else None, "pop_note": self.note_for(level)}


def live_info(area_id: str) -> PopInfo:
    return PopInfo(LIVE, area_id, None)


_SQL = """
select a.id, a.pop_mode, a.pop_source_area_id as src_id, s.name as src_name
  from app.areas a left join app.areas s on s.id = a.pop_source_area_id
 where a.id = any(%(ids)s)
"""


def _make(row: dict[str, Any]) -> PopInfo:
    mode = row["pop_mode"] if row["pop_mode"] in MODES else LIVE
    if mode == BORROWED and row["src_id"] is None:
        mode = PATTERN  # 빌려 올 곳이 비어 있으면 거짓 값을 만들지 않고 평소 패턴으로 내린다
    if mode == BORROWED:
        return PopInfo(BORROWED, row["src_id"], row["src_name"])
    if mode == PATTERN:
        return PopInfo(PATTERN, None, None)
    return PopInfo(LIVE, row["id"], None)


async def load_pop_infos(conn: AsyncConnection[Any], area_ids: list[str]) -> dict[str, PopInfo]:
    """상권 id → PopInfo. 기존 5곳은 DB를 읽지 않고 live."""
    out = {a: live_info(a) for a in area_ids}
    yj = [a for a in area_ids if a in YAJANG_IDS]
    if yj:
        cur = await conn.execute(_SQL, {"ids": yj})
        for r in await cur.fetchall():
            out[r["id"]] = _make(r)
    return out


async def load_pop_info(conn: AsyncConnection[Any], area_id: str) -> PopInfo:
    return (await load_pop_infos(conn, [area_id]))[area_id]


async def pattern_level_now(conn: AsyncConnection[Any], area_id: str, now: datetime) -> str | None:
    """지금(KST 달력 요일·시각)의 평소 패턴 단계. 밤 검증 시각(18~02시) 밖이거나 행이 없으면 None → 문장을 붙이지 않는다(값을 지어내지 않는다)."""
    t = now.astimezone(KST)
    if t.hour not in PATTERN_HOURS:
        return None
    cur = await conn.execute("select level from app.area_pop_pattern where area_id = %(a)s and dow = %(d)s and hour = %(h)s", {"a": area_id, "d": t.weekday(), "h": t.hour})
    row = await cur.fetchone()
    return row["level"] if row else None


async def fields_now(conn: AsyncConnection[Any], area_id: str, now: datetime) -> dict[str, Any]:
    """응답 세 필드. 평소 패턴 상권만 지금 시각의 상대 수준 문장이 붙는다(DB 한 번 더)."""
    info = await load_pop_info(conn, area_id)
    level = await pattern_level_now(conn, area_id, now) if info.mode == PATTERN else None
    return info.fields(level)
