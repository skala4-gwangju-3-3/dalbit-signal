"""미리 보기는 구역의 실제 주택가 거리를 쓴다(DB 없이)."""
import pytest

from app.domain.actions import service


class _Cur:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class _Conn:
    def __init__(self, row):
        self.row = row

    async def execute(self, *_a, **_k):
        return _Cur(self.row)


@pytest.mark.asyncio
async def test_preview_adjacent_has_outdoor_task():
    items = await service.preview_items(_Conn({"zone_id": "SS-2", "adj": "adjacent"}), "s")
    assert [i["text"] for i in items] == ["야외석 22시 정리"] and all(i["assumed"] for i in items)


@pytest.mark.asyncio
@pytest.mark.parametrize("adj", ["one_block", "apart"])
async def test_preview_not_adjacent_is_empty(adj):
    assert await service.preview_items(_Conn({"zone_id": "SR-1", "adj": adj}), "s") == []
