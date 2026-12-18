#!/usr/bin/env python3
"""배포 직후 첫 요청(콜드 스타트) 측정. 배포가 끝나자마자 1초 간격으로 /api/health 를 부르고,
응답의 version이 처음으로 새 배포 값이 된 요청 = 새 인스턴스의 첫 요청으로 본다(연결은 매번 새로, TLS 포함).
사용: python3 loadtest/cold_after_deploy.py --old dpl_XXXX --out loadtest/results/2026-12-16/tuning/cold.jsonl --label after2
주의: Vercel이 새 배포를 미리 데우거나(예열) 예약 작업(5분 수집)이 먼저 깨웠으면 첫 요청이 따뜻할 수 있다. 그 경우도 그대로 기록한다.
"""
import argparse
import json
import ssl
import time
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="https://dalbit-signal.vercel.app")
ap.add_argument("--old", required=True, help="이전 배포 version 값(dpl_…)")
ap.add_argument("--out", required=True)
ap.add_argument("--label", required=True)
a = ap.parse_args()
ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
rows = []
seen_new = 0
for i in range(180):
    t = time.perf_counter()
    r = urllib.request.urlopen(a.base + "/api/health", context=ctx, timeout=30)
    body = json.loads(r.read())
    ms = (time.perf_counter() - t) * 1000
    v = body.get("version")
    row = {"i": i, "ms": round(ms, 1), "version": v, "server_timing": r.headers.get("server-timing"), "vercel_id": (r.headers.get("x-vercel-id") or "")[:12]}
    if v != a.old:
        seen_new += 1
        row["nth_new"] = seen_new
        rows.append(row)
        print(row, flush=True)
        if seen_new >= 5:
            break
    time.sleep(1)
with open(a.out, "a") as f:
    f.write(json.dumps({"label": a.label, "at": time.strftime("%H:%M:%S"), "old": a.old, "rows": rows}, ensure_ascii=False) + "\n")
