"""app.settings 읽기(60초 이내 캐시). 값은 jsonb 그대로(dict)."""
from __future__ import annotations

import time
from typing import Any

from app.core import db

TTL_S = 30.0
_cache: dict[str, Any] = {"at": 0.0, "data": {}}


async def load_all(force: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    if not force and _cache["data"] and now - _cache["at"] < TTL_S:
        return _cache["data"]  # type: ignore[no-any-return]
    try:
        async with db.tx() as conn:
            cur = await conn.execute("select key, value from app.settings")
            rows = await cur.fetchall()
    except Exception:  # noqa: BLE001  읽기 한 번의 실패가 모든 요청의 오류가 되지 않게, 마지막 성공 값으로 버틴다(없으면 그대로 던진다)
        if _cache["data"]:
            _cache["at"] = now - TTL_S + 5.0  # 5초 뒤 다시 시도(매 요청이 DB 를 두드리지 않게)
            return _cache["data"]  # type: ignore[no-any-return]
        raise
    _cache["data"] = {r["key"]: r["value"] for r in rows}
    _cache["at"] = now
    return _cache["data"]  # type: ignore[no-any-return]


async def get(key: str, default: Any = None) -> Any:
    return (await load_all()).get(key, default)


def invalidate() -> None:
    _cache["at"] = 0.0
