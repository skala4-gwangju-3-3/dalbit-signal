#!/usr/bin/env python3
"""초안·승인 동시 교착 재현(로컬 API 대상, AI_MODE=mock). 같은 신고에 reply-draft 와 reply 를 동시에 보낸다.
사용: cd api && uv run python ../loadtest/deadlock_repro.py --base http://127.0.0.1:8771 --n 15 --label before
결과: 상태 코드 분포(500 = 교착 등 처리 안 된 오류). 만든 신고는 끝에 is_test·보관.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import os
import sys
import uuid
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from tests import conftest  # noqa: E402

CSRF = {"X-Requested-With": "dalbit-web"}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", default="../loadtest/results/2026-12-16/tuning/deadlock_repro.jsonl")
    a = ap.parse_args()
    with psycopg.connect(conftest.session_dsn()) as conn:
        qr = conn.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()[0]  # type: ignore[index]
    codes = []
    stats: collections.Counter[str] = collections.Counter()
    async with httpx.AsyncClient(base_url=a.base, timeout=30, headers={"X-Forwarded-For": f"10.9.{os.getpid() % 250}.7"}) as c:
        r = await c.post("/api/v1/auth/login", json={"email": os.environ["DEMO_EMAIL_duty"], "password": os.environ["DEMO_PASSWORD_duty"]}, headers=CSRF)
        assert r.status_code == 200, r.status_code
        sh = {"Cookie": f"dalbit_session={r.cookies.get('dalbit_session')}", **CSRF}
        c.cookies.clear()
        for i in range(a.n):
            r = await c.post("/api/v1/public/reports", json={"qr_token": qr, "text": f"[교착재현] 골목 쓰레기 {i} {uuid.uuid4().hex[:4]}", "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4()), **CSRF})
            code = r.json()["public_code"]
            codes.append(code)
            with psycopg.connect(conftest.session_dsn()) as conn:
                rid = str(conn.execute("select id from app.reports where public_code = %s", (code,)).fetchone()[0])  # type: ignore[index]
            await c.post(f"/api/v1/reports/{rid}/ack", headers=sh)
            await c.post(f"/api/v1/reports/{rid}/resolve", json={"code": "cleaned"}, headers=sh)
            d, p = await asyncio.gather(
                c.post(f"/api/v1/reports/{rid}/reply-draft", json={}, headers=sh),
                c.post(f"/api/v1/reports/{rid}/reply", json={"text": "[교착재현] 확인하고 조치했습니다.", "kind": "final"}, headers=sh),
            )
            stats[f"draft {d.status_code}"] += 1
            stats[f"reply {p.status_code}"] += 1
    with psycopg.connect(conftest.session_dsn()) as conn:
        conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code = any(%s))", (codes,))
        conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))
    print(a.label, dict(stats))
    with open(a.out, "a") as f:
        f.write(json.dumps({"label": a.label, "n": a.n, "stats": dict(stats)}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
