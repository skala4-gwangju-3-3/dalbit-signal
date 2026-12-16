#!/usr/bin/env python3
"""서버 시간 분해(로컬 uvicorn 대상). 같은 GET을 동시성 c로 N번 보내 총 시간과 Server-Timing(app·db)을 모은다.
db는 풀 연결을 얻을 때까지 기다린 시간까지 포함한다(core/db.tx Stopwatch). 사용:
  cd api && uv run python ../loadtest/breakdown_p5.py --base http://127.0.0.1:8765 --code <번호> --t <토큰> --conc 1,10,30,60 --n 300
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import time

import httpx


def pct(v: list[float], p: float) -> float:
    s = sorted(v)
    return round(s[min(len(s) - 1, int(p * len(s)))], 1)


async def run(base: str, path: str, conc: int, n: int) -> dict:
    lim = asyncio.Semaphore(conc)
    tot: list[float] = []
    app: list[float] = []
    dbt: list[float] = []
    errs = 0
    async with httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=conc + 5)) as c:
        async def one() -> None:
            nonlocal errs
            async with lim:
                t = time.perf_counter()
                r = await c.get(base + path)
                tot.append((time.perf_counter() - t) * 1000)
                if r.status_code >= 400:
                    errs += 1
                st = r.headers.get("server-timing", "")
                m1, m2 = re.search(r"app;dur=([\d.]+)", st), re.search(r"db;dur=([\d.]+)", st)
                app.append(float(m1.group(1)) if m1 else 0)
                dbt.append(float(m2.group(1)) if m2 else 0)
        t0 = time.perf_counter()
        await asyncio.gather(*[one() for _ in range(n)])
        wall = time.perf_counter() - t0
    return {"conc": conc, "n": n, "errors": errs, "rps": round(n / wall, 1), "total_p50": pct(tot, .5), "total_p95": pct(tot, .95),
            "db_p50": pct(dbt, .5), "db_p95": pct(dbt, .95), "app_p50": pct(app, .5), "app_p95": pct(app, .95)}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8765")
    ap.add_argument("--path", required=True)
    ap.add_argument("--conc", default="1,10,30,60")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--out")
    a = ap.parse_args()
    rows = []
    for cc in [int(x) for x in a.conc.split(",")]:
        rows.append(await run(a.base, a.path, cc, a.n if cc > 1 else min(a.n, 60)))
        print(json.dumps(rows[-1]), flush=True)
    if a.out:
        with open(a.out, "a") as f:
            f.write(json.dumps({"path": re.sub(r"(zones/)[A-Za-z0-9_-]+", r"\1<QR>", re.sub(r"t=[0-9a-f]+", "t=<token>", a.path)), "at": time.strftime("%H:%M:%S"), "rows": rows}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
