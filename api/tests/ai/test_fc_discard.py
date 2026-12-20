"""V1-07: 늦은 판정을 저장하는 _discard 는 열린 트랜잭션 안에서 설정(appsettings)을 다시 읽지 않는다. DB 없이 가짜 연결로 본다."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from app.adapters.jev import JevResult
from app.domain.ai import pipeline


class _Conn:
    def __init__(self) -> None:
        self.sqls: list[str] = []
        self.params: list[Any] = []

    async def execute(self, sql: str, params: Any = ()) -> Any:
        self.sqls.append(sql)
        self.params.append(params)
        return SimpleNamespace(rowcount=1)


def _res() -> JevResult:
    return JevResult(category="noise", cat_p=0.9, urgency="normal", urg_p=0.9, manipulation_p=0.0, abuse_p=0.9, pii_p=0.0, spam_p=0.0, tokens_in=1, latency_ms=5, model="mock")


def test_discard_uses_the_flag_it_is_given_and_never_reads_settings(monkeypatch):
    async def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("열린 트랜잭션 안에서 설정을 읽었다")

    monkeypatch.setattr(pipeline.appsettings, "get", boom)
    conn = _Conn()
    row = {"id": "r1", "text_masked": "글"}
    asyncio.run(pipeline._discard(conn, row, "local", [], [], "schema", "ai", res=_res(), elapsed=5, summary="요약", flag="abuse"))
    upd = next(p for s, p in zip(conn.sqls, conn.params, strict=True) if "is_flagged" in s)
    assert upd[6] is True and upd[9] == "abuse"  # 넘겨 받은 사유가 그대로 저장된다
