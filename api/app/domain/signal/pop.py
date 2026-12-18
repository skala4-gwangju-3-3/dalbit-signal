"""인구 축의 출처(pop_mode): live(자기 실시간) · borrowed(가까운 관측 장소 값) · pattern(11월 생활인구 평소 패턴).

기존 5곳은 항상 live라서 DB를 읽지 않는다(스위치가 꺼져 있어도, 아직 열이 없는 DB에서도 같은 동작).
새 6곳(yj-*)만 app.areas.pop_mode·pop_source_area_id를 읽는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg import AsyncConnection

from app.core.areas import YAJANG_IDS

LIVE, BORROWED, PATTERN = "live", "borrowed", "pattern"
MODES = (LIVE, BORROWED, PATTERN)

PATTERN_TAG = "평소 패턴, 실시간 아님"
NOTE_PATTERN = (
    "서울시 실시간 인구 121곳에 이 골목이 없고 가까운 유동인구 센서도 없어요. "
    "그래서 11월 생활인구로 같은 요일·같은 시간의 평소 수준을 보여 드려요."
)


def note_borrowed(source_name: str) -> str:
    return f"서울시는 골목 단위 실시간 인구를 주지 않아요. 가장 가까운 관측 장소 {source_name}의 값을 써요."


@dataclass(frozen=True)
class PopInfo:
    mode: str = LIVE
    source_id: str | None = None  # 인구 스냅샷을 읽을 상권 id(live=자기 자신, borrowed=빌려 오는 상권, pattern=None)
    source_name: str | None = None  # borrowed일 때만(화면 '○○ 값')

    @property
    def note(self) -> str | None:
        if self.mode == BORROWED:
            return note_borrowed(self.source_name or "가까운 관측 장소")
        if self.mode == PATTERN:
            return NOTE_PATTERN
        return None

    def fields(self) -> dict[str, Any]:
        """응답 세 필드(계약 PopMode·pop_source_name·pop_note)."""
        return {"pop_mode": self.mode, "pop_source_name": self.source_name if self.mode == BORROWED else None, "pop_note": self.note}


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
