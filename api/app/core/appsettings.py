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
    async with db.tx() as conn:
        cur = await conn.execute("select key, value from app.settings")
        rows = await cur.fetchall()
    _cache["data"] = {r["key"]: r["value"] for r in rows}
    _cache["at"] = now
    return _cache["data"]  # type: ignore[no-any-return]


async def get(key: str, default: Any = None) -> Any:
    return (await load_all()).get(key, default)


def invalidate() -> None:
    _cache["at"] = 0.0
