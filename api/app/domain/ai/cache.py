"""AI 결과 캐시(app.ai_cache, 7일). 키 = sha256(purpose|model|prompt_version|정규화한 가린 글)."""
from __future__ import annotations

import hashlib
from typing import Any

from psycopg.types.json import Jsonb

from app.domain.ai.intake import normalize

TTL_DAYS = 7


def make_key(purpose: str, model: str, prompt_version: str, masked_text: str) -> bytes:
    return hashlib.sha256(f"{purpose}|{model}|{prompt_version}|{normalize(masked_text)}".encode()).digest()


async def lookup(conn: Any, key: bytes) -> dict[str, Any] | None:
    cur = await conn.execute(
        "update app.ai_cache set hits = hits + 1, last_hit_at = now() where key = %s and created_at > now() - interval '7 days' returning result",
        (key,),
    )
    row = await cur.fetchone()
    return None if row is None else dict(row["result"])


async def put(conn: Any, key: bytes, purpose: str, model: str, prompt_version: str, result: dict[str, Any]) -> None:
    await conn.execute(
        "insert into app.ai_cache (key, purpose, model, prompt_version, result) values (%s, %s, %s, %s, %s) "
        "on conflict (key) do update set result = excluded.result, created_at = now(), hits = 0, last_hit_at = null",
        (key, purpose, model, prompt_version, Jsonb(result)),
    )
