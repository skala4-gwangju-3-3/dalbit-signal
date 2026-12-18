#!/usr/bin/env python3
"""운영 지연 측정(평균 1건/초 이하, Vercel 공정 사용 규칙). probe_backend.py + AI 판정·초안 시간.

사용: cd api && uv run python ../loadtest/probe_latency.py --n 40 --ai 10 --out ../loadtest/results/2026-12-16/tuning_<라벨>.json
- 라운드마다: 구역·설정·신호·내 신고·접수·직원 목록·직원 신호 (7건, 1초 간격)
- 앞 --ai 건의 접수는 이어서 classify(실제 Jev) → reply-draft(실제 luna)를 부른다.
- 접수→분류: DB의 ai_classified_at - created_at, ai_source. 초안: reply-draft 응답 시간(클라이언트).
- 끝에 만든 신고는 is_test·보관 처리한다(지우지 않음).
비밀값은 비밀 파일에서 환경 변수로만 읽고 출력하지 않는다.
"""
from __future__ import annotations

import argparse
import http.cookiejar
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
from tests import conftest  # noqa: E402,F401  (비밀 파일을 환경 변수로 올린다)

CSRF = {"X-Requested-With": "dalbit-web"}


def pct(v: list[float], p: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, int(p * len(s)))]


def summarize(vals: list[dict]) -> dict:
    ms = [x["ms"] for x in vals]
    return {"n": len(vals), "errors": sum(1 for x in vals if x["status"] >= 400), "p50": round(statistics.median(ms), 1),
            "p95": round(pct(ms, 0.95), 1), "p99": round(pct(ms, 0.99), 1), "max": round(max(ms), 1),
            "app_p50": statistics.median([x["app"] for x in vals]), "db_p50": statistics.median([x["db"] for x in vals]),
            "statuses": sorted({x["status"] for x in vals})}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://dalbit-signal.vercel.app")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--ai", type=int, default=10, help="실제 AI(분류+초안)를 붙일 접수 수")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    base = a.base.rstrip("/")
    with psycopg.connect(conftest.session_dsn()) as conn:
        qr = conn.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()[0]  # type: ignore[index]
    c = httpx.Client(timeout=30, headers={"User-Agent": "dalbit-probe"})
    c.cookies.jar.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))
    last = [0.0]
    res: dict[str, list[dict]] = {}
    codes: list[str] = []
    ai_rows: list[dict] = []

    def call(label: str, method: str, path: str, nowait: bool = False, **kw):  # type: ignore[no-untyped-def]
        wait = 1.0 - (time.time() - last[0])
        if wait > 0 and not nowait:
            time.sleep(wait)
        t = time.perf_counter()
        r = c.request(method, base + path, **kw)
        ms = (time.perf_counter() - t) * 1000
        last[0] = time.time()
        st = r.headers.get("server-timing", "")
        m_app = re.search(r"app;dur=([\d.]+)", st)
        m_db = re.search(r"db;dur=([\d.]+)", st)
        res.setdefault(label, []).append({"ms": ms, "app": float(m_app.group(1)) if m_app else 0.0,
                                          "db": float(m_db.group(1)) if m_db else 0.0, "status": r.status_code,
                                          "region": r.headers.get("x-vercel-id", "").split("::")[0]})
        return r

    login = call("login", "POST", "/api/v1/auth/login", json={"email": os.environ["DEMO_EMAIL_duty"], "password": os.environ["DEMO_PASSWORD_duty"]}, headers=CSRF)
    cookie = login.cookies.get("dalbit_session") or re.search(r"dalbit_session=([^;]+)", login.headers.get("set-cookie", "")).group(1)  # type: ignore[union-attr]
    sh = {"Cookie": f"dalbit_session={cookie}", **CSRF}
    first = call("create_report", "POST", "/api/v1/public/reports", json={"qr_token": qr, "text": "[측정] 골목 쓰레기", "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4())})
    code, tok = first.json()["public_code"], first.json()["status_token"]
    codes.append(code)
    texts = ["[측정] 골목에 쓰레기가 쌓였어요", "[측정] 가게 앞에서 너무 시끄럽게 떠들어요", "[측정] 인도에 오토바이가 세워져 지나갈 수가 없어요",
             "[측정] 담배 연기가 창문으로 들어와요", "[측정] 술 취한 사람이 길에 누워 있어요"]
    for i in range(a.n):
        call("zone", "GET", f"/api/v1/public/zones/{qr}")
        call("public_config", "GET", "/api/v1/public/config")
        call("public_signal", "GET", "/api/v1/public/signal?area=seongsu-cafe")
        call("my_report", "GET", f"/api/v1/public/reports/{code}?t={tok}")
        txt = texts[i % len(texts)] + (f" ({uuid.uuid4().hex[:6]})" if len(ai_rows) < a.ai else "")  # AI 대상은 캐시를 피하려고 글을 조금씩 다르게
        r = call("create_report", "POST", "/api/v1/public/reports", json={"qr_token": qr, "text": txt, "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4())})
        if r.status_code == 201:
            j = r.json()
            codes.append(j["public_code"])
            if len(ai_rows) < a.ai:
                # 화면처럼 접수증을 받자마자 분류를 부른다(간격 없음, 앞뒤 1초 쉼으로 평균 1건/초 유지)
                cr = call("classify", "POST", f"/api/v1/public/reports/{j['public_code']}/classify?t={j['status_token']}", nowait=True, headers=CSRF)
                with psycopg.connect(conftest.session_dsn()) as conn:
                    rid = conn.execute("select id from app.reports where public_code = %s", (j["public_code"],)).fetchone()[0]  # type: ignore[index]
                dr = call("reply_draft", "POST", f"/api/v1/reports/{rid}/reply-draft", headers=sh, json={})
                ai_rows.append({"code": j["public_code"], "classify_status": cr.status_code, "draft_status": dr.status_code,
                                "draft_ms": res["reply_draft"][-1]["ms"],
                                "draft_source": (dr.json() or {}).get("source") if dr.status_code < 300 else None})
        call("staff_list", "GET", "/api/v1/reports?limit=50", headers=sh)
        call("staff_signals", "GET", "/api/v1/signals?area=seongsu-cafe", headers=sh)
    out: dict = {k: summarize(v) for k, v in res.items()}
    with psycopg.connect(conftest.session_dsn()) as conn:
        rows = conn.execute(
            "select public_code, ai_source::text, ai_model, ai_latency_ms, extract(epoch from ai_classified_at - created_at) * 1000 as ms"
            " from app.reports where public_code = any(%s)", ([x["code"] for x in ai_rows],)).fetchall()
        conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code = any(%s))", (codes,))
        conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))
    cls = [{"code": r[0], "ai_source": r[1], "ai_model": r[2], "ai_latency_ms": r[3], "intake_to_class_ms": float(r[4]) if r[4] is not None else None} for r in rows]
    done = [x["intake_to_class_ms"] for x in cls if x["intake_to_class_ms"] is not None]
    out["P3_intake_to_classified"] = {"n": len(cls), "classified": len(done), "ai_sources": sorted({x["ai_source"] for x in cls}),
                                      "p50": round(statistics.median(done), 1) if done else None, "p95": round(pct(done, 0.95), 1) if done else None,
                                      "max": round(max(done), 1) if done else None, "rows": cls}
    out["P4_draft"] = {"rows": ai_rows, "sources": sorted({str(x["draft_source"]) for x in ai_rows})}
    for k, v in out.items():
        if "p95" in v and "n" in v and k not in ("P3_intake_to_classified",):
            print(f"{k:<16} n={v['n']:>3} err={v['errors']} p50={v['p50']:>7} p95={v['p95']:>7} p99={v['p99']:>7} max={v['max']:>7} app={v['app_p50']} db={v['db_p50']}")
    p3 = out["P3_intake_to_classified"]
    print(f"접수→분류 n={p3['n']} 분류됨={p3['classified']} 출처={p3['ai_sources']} p50={p3['p50']} p95={p3['p95']} max={p3['max']}")
    print(f"초안 출처={out['P4_draft']['sources']}")
    regions = sorted({x["region"] for v in res.values() for x in v})
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"base": base, "n_rounds": a.n, "measured_at": time.strftime("%Y-%m-%d %H:%M:%S%z"),
                                       "where": "이 맥(서울, 집 유선), 연결 유지, 1건/초", "regions": regions, "results": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("정리: 시험 신고", len(codes), "건 is_test·보관 처리. 리전", regions)
    return 0


if __name__ == "__main__":
    sys.exit(main())
