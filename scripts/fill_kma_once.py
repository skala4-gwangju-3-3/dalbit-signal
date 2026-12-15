"""기상청 단기예보를 지금 한 번 받아 app.weather_forecasts에 넣는다(최초 채우기, 3시간 가드는 이번 한 번만 건너뜀).

사용: scripts/fill_kma_once.sh   (비밀 파일을 읽어 환경 변수로 올린 뒤 이 파일을 uv로 실행. 값은 찍지 않는다)
공공 API는 한 번만 부른다. 이미 같은 발표분이 있으면 줄이 늘지 않는다(unique nx, ny, base_time).
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from app.core import db  # noqa: E402
from app.domain.collect import service  # noqa: E402


async def main() -> int:
    await db.open_pool()
    try:
        res = await service.run(["kma"], mode="live", force_kma=True)
        print("collect kma:", res)
        async with db.tx() as conn:
            cur = await conn.execute("select count(*)::int as n, max(base_time) as base, max(fetched_at) as fetched from app.weather_forecasts")
            row = await cur.fetchone()
            print("weather_forecasts:", row)
        return 0 if res["ok"] == 1 and res["failed"] == 0 else 1
    finally:
        await db.close_pool()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
