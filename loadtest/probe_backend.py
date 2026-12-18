#!/usr/bin/env python3
"""운영 주소 지연 측정(평균 1건/초 이하, Vercel 공정 사용 규칙). 접수한 시험 신고는 끝에 DB에서 is_test·보관 처리한다.

사용: cd api && uv run python ../loadtest/probe_backend.py --base https://dalbit-signal.vercel.app --n 40 --out ../loadtest/results/2026-12-16/probe_backend.json
측정 장소: 이 맥(서울, 집 유선). 클라이언트에서 잰 한 요청의 총 시간(연결 유지, 첫 요청만 연결 포함) + 응답 Server-Timing(app/db).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
import uuid
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from tests import conftest  # noqa: E402  (비밀 파일을 환경 변수로 올린다. 값은 출력하지 않는다)

CSRF = {"X-Requested-With": "dalbit-web"}


def pct(v: list[float], p: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, int(p * len(s)))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://dalbit-signal.vercel.app")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--out")
    a = ap.parse_args()
    base = a.base.rstrip("/")
    with psycopg.connect(conftest.session_dsn()) as conn:
        qr = conn.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()[0]  # type: ignore[index]
    c = httpx.Client(timeout=30, headers={"User-Agent": "dalbit-probe/1"})
    c.cookies.jar.set_policy(__import__("http.cookiejar").cookiejar.DefaultCookiePolicy(allowed_domains=[]))  # 쿠키를 저장하지 않는다(기기 한도에 안 걸리게)
    last = [0.0]
    res: dict[str, list[dict[str, float]]] = {}
    codes: list[str] = []

    def call(label: str, method: str, path: str, **kw):  # type: ignore[no-untyped-def]
        wait = 1.0 - (time.time() - last[0])
        if wait > 0:
            time.sleep(wait)
        t = time.perf_counter()
        r = c.request(method, base + path, **kw)
        ms = (time.perf_counter() - t) * 1000
        last[0] = time.time()
        st = r.headers.get("server-timing", "")
        m = re.search(r"app;dur=([\d.]+), db;dur=([\d.]+)", st)
        res.setdefault(label, []).append({"ms": ms, "app": float(m.group(1)) if m else 0.0, "db": float(m.group(2)) if m else 0.0, "status": r.status_code})
        return r

    login = call("login", "POST", "/api/v1/auth/login", json={"email": os.environ["DEMO_EMAIL_duty"], "password": os.environ["DEMO_PASSWORD_duty"]}, headers=CSRF)
    cookie = login.cookies.get("dalbit_session") or re.search(r"dalbit_session=([^;]+)", login.headers.get("set-cookie", "")).group(1)  # type: ignore[union-attr]
    sh = {"Cookie": f"dalbit_session={cookie}", **CSRF}
    first = call("create_report", "POST", "/api/v1/public/reports", json={"qr_token": qr, "text": "측정 시험: 골목 쓰레기", "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4())})
    code, tok = first.json()["public_code"], first.json()["status_token"]
    codes.append(code)
    for _ in range(a.n):
        call("zone", "GET", f"/api/v1/public/zones/{qr}")
        call("public_config", "GET", "/api/v1/public/config")
        call("public_signal", "GET", "/api/v1/public/signal?area=seongsu-cafe")
        call("my_report", "GET", f"/api/v1/public/reports/{code}?t={tok}")
        r = call("create_report", "POST", "/api/v1/public/reports", json={"qr_token": qr, "text": "측정 시험: 골목에 쓰레기가 쌓였어요", "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4())})
        if r.status_code == 201:
            codes.append(r.json()["public_code"])
        call("staff_list", "GET", "/api/v1/reports?limit=50", headers=sh)
        call("staff_signals", "GET", "/api/v1/signals?area=seongsu-cafe", headers=sh)
    print(f"{'경로':<16}{'n':>4}{'오류':>5}{'p50':>7}{'p95':>7}{'p99':>7}{'max':>7}  {'app p50':>8}{'db p50':>8}")
    out = {}
    for k, v in res.items():
        ms = [x["ms"] for x in v]
        err = sum(1 for x in v if x["status"] >= 400)
        row = {"n": len(v), "errors": err, "p50": statistics.median(ms), "p95": pct(ms, 0.95), "p99": pct(ms, 0.99), "max": max(ms),
               "app_p50": statistics.median([x["app"] for x in v]), "db_p50": statistics.median([x["db"] for x in v])}
        out[k] = row
        print(f"{k:<16}{row['n']:>4}{err:>5}{row['p50']:>7.0f}{row['p95']:>7.0f}{row['p99']:>7.0f}{row['max']:>7.0f}  {row['app_p50']:>8.1f}{row['db_p50']:>8.1f}")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"base": base, "n_rounds": a.n, "measured_at": time.strftime("%Y-%m-%d %H:%M:%S%z"), "results": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    with psycopg.connect(conftest.session_dsn()) as conn:
        conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code = any(%s))", (codes,))
        conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))
    print("정리: 시험 신고", len(codes), "건 is_test·보관 처리")
    return 0


if __name__ == "__main__":
    sys.exit(main())
