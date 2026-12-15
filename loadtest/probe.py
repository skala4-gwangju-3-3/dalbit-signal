#!/usr/bin/env python3
"""배포 주소 지연 측정(표준 라이브러리만). Vercel 정책상 평균 1건/초 이하로만 보낸다(SPEC 0-5).

경로 이름:
  health        GET /api/health                        (DB select 1)
  zone          GET /api/v1/public/zones/{token}?r=N   (DB 1쿼리. r=N 으로 CDN 캐시를 비켜 원 서버를 잰다)
  zone_cached   GET /api/v1/public/zones/{token}       (CDN 캐시가 걸린 실제 주민 경로)
  post          POST /api/v1/public/reports            (0단계 뼈대 쓰기. X-Internal-Secret 필요, is_test 저장)

모드:
  순차(기본)  --concurrency 1   --interval 1.0   → 1건/초
  묶음        --concurrency 10  --period 10.0    → 10건 동시 묶음을 10초마다(평균 1건/초)
  콜드        --cold --idle-min 20 --repeat 5    → 20분 쉬고 1건, 5번(경로마다 따로 쉬지 않고 health 한 건)

비밀값(토큰·내부 비밀)은 환경 변수로만 받고 출력하지 않는다:
  PROBE_ZONE_TOKEN, PROBE_SECRET(post 용)
사용 예:
  python3 loadtest/probe.py --base https://dalbit-signal.vercel.app --paths health,zone --n 100 --label home --out loadtest/results/2026-12-16/probe_c1.csv
"""
import argparse
import csv
import http.client
import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.parse

FIELDS = ["ts", "label", "path", "concurrency", "i", "status", "total_ms", "ttfb_ms", "app_ms", "db_ms", "bytes",
          "vercel_region", "vercel_cache", "fresh_conn", "err"]


def parse_timing(h):
    out = {}
    for m in re.finditer(r"(\w+);dur=([0-9.]+)", h or ""):
        out[m.group(1)] = float(m.group(2))
    return out


class Client:
    def __init__(self, base, fresh=False):
        u = urllib.parse.urlparse(base)
        self.host, self.fresh = u.netloc, fresh
        # python.org 설치본은 시스템 인증서를 못 읽는 일이 있어 macOS 기본 묶음을 먼저 쓴다
        cafile = next((c for c in ("/etc/ssl/cert.pem",) if os.path.exists(c)), None)
        self.ctx = ssl.create_default_context(cafile=cafile)
        self.conn = None

    def _connect(self):
        self.conn = http.client.HTTPSConnection(self.host, timeout=20, context=self.ctx)

    def request(self, method, path, body=None, headers=None):
        if self.fresh or self.conn is None:
            if self.conn:
                self.conn.close()
            self._connect()
        assert self.conn is not None
        t0 = time.perf_counter()
        try:
            self.conn.request(method, path, body=body, headers=headers or {})
            resp = self.conn.getresponse()
            ttfb = (time.perf_counter() - t0) * 1000
            data = resp.read()
            total = (time.perf_counter() - t0) * 1000
            return resp, data, ttfb, total, ""
        except Exception as e:  # 연결 끊김 등은 기록하고 다음 요청에서 새로 붙는다
            self.conn = None
            return None, b"", 0.0, (time.perf_counter() - t0) * 1000, type(e).__name__


def build(path_name, i, token, secret):
    if path_name == "health":
        return "GET", "/api/health", None, {}
    if path_name == "zone":
        return "GET", f"/api/v1/public/zones/{token}?r={int(time.time() * 1000)}-{i}", None, {}
    if path_name == "zone_cached":
        return "GET", f"/api/v1/public/zones/{token}", None, {}
    if path_name == "post":
        body = json.dumps({"qr_token": token, "text": "[측정]", "lang": "ko"})
        return "POST", "/api/v1/public/reports", body, {"Content-Type": "application/json", "X-Internal-Secret": secret}
    raise SystemExit(f"모르는 경로 이름: {path_name}")


def one(client, args, path_name, i, token, secret, label, conc):
    method, path, body, headers = build(path_name, i, token, secret)
    resp, data, ttfb, total, err = client.request(method, path, body, headers)
    st = parse_timing(resp.getheader("server-timing") if resp else "")
    vid = (resp.getheader("x-vercel-id") or "") if resp else ""
    return {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "label": label, "path": path_name, "concurrency": conc, "i": i,
        "status": resp.status if resp else 0, "total_ms": round(total, 1), "ttfb_ms": round(ttfb, 1),
        "app_ms": st.get("app", ""), "db_ms": st.get("db", ""), "bytes": len(data),
        "vercel_region": vid.split("::")[0] + "/" + (vid.split("::")[1] if "::" in vid else ""),
        "vercel_cache": (resp.getheader("x-vercel-cache") or "") if resp else "", "fresh_conn": int(client.fresh), "err": err,
    }


def pct(vals, p):
    if not vals:
        return float("nan")
    s = sorted(vals)
    k = (len(s) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def summarize(rows):
    out = {}
    for name in sorted({r["path"] for r in rows}):
        rs = [r for r in rows if r["path"] == name]
        ok = [r for r in rs if r["status"] in (200, 201)]
        t = [r["total_ms"] for r in ok]
        db = [float(r["db_ms"]) for r in ok if r["db_ms"] != ""]
        app = [float(r["app_ms"]) for r in ok if r["app_ms"] != ""]
        out[name] = {
            "n": len(rs), "errors": len(rs) - len(ok),
            "p50": round(pct(t, 50), 1), "p95": round(pct(t, 95), 1), "p99": round(pct(t, 99), 1), "max": round(max(t), 1) if t else None,
            "ttfb_p50": round(pct([r["ttfb_ms"] for r in ok], 50), 1),
            "db_p50": round(pct(db, 50), 1) if db else None, "db_p95": round(pct(db, 95), 1) if db else None,
            "app_p50": round(pct(app, 50), 1) if app else None,
            "cache_hit": sum(1 for r in ok if r["vercel_cache"] == "HIT"),
            "regions": sorted({r["vercel_region"] for r in rs}),
        }
    return out


def write(rows, out):
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    new = not os.path.exists(out)
    with open(out, "a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


def run_sequential(args, path_name, token, secret):
    client, rows = Client(args.base, args.fresh), []
    for i in range(args.n):
        t0 = time.perf_counter()
        rows.append(one(client, args, path_name, i, token, secret, args.label, 1))
        time.sleep(max(0.0, args.interval - (time.perf_counter() - t0)))
    return rows


def run_bursts(args, path_name, token, secret):
    bursts, rows, lock = args.n // args.concurrency, [], threading.Lock()
    clients = [Client(args.base, args.fresh) for _ in range(args.concurrency)]
    for b in range(bursts):
        t0 = time.perf_counter()
        barrier = threading.Barrier(args.concurrency)

        def work(k, b=b, barrier=barrier):
            barrier.wait()
            r = one(clients[k], args, path_name, b * args.concurrency + k, token, secret, args.label, args.concurrency)
            with lock:
                rows.append(r)

        ths = [threading.Thread(target=work, args=(k,)) for k in range(args.concurrency)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        time.sleep(max(0.0, args.period - (time.perf_counter() - t0)))
    return rows


def run_cold(args, token, secret):
    rows = []
    for k in range(args.repeat):
        print(f"[cold {k + 1}/{args.repeat}] {args.idle_min}분 쉰다…", flush=True)
        time.sleep(args.idle_min * 60)
        client = Client(args.base, fresh=True)
        r = one(client, args, "health", k, token, secret, args.label + f"-cold{args.idle_min}m", 1)
        rows.append(r)
        # 같은 인스턴스가 이어서 답하는지: 곧바로 두 번째(따뜻한) 요청
        r2 = one(Client(args.base, fresh=True), args, "zone", k, token, secret, args.label + f"-after-cold{args.idle_min}m", 1)
        rows.append(r2)
        print(f"  cold health {r['total_ms']} ms (status {r['status']}, {r['vercel_region']}), 바로 뒤 zone {r2['total_ms']} ms", flush=True)
        write([r, r2], args.out)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--paths", default="health,zone,zone_cached")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--interval", type=float, default=1.0, help="순차 모드 간격(초)")
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--period", type=float, default=10.0, help="묶음 모드 주기(초). 평균 요청률 = concurrency/period")
    ap.add_argument("--fresh", action="store_true", help="요청마다 새 TCP·TLS 연결")
    ap.add_argument("--label", default="home")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cold", action="store_true")
    ap.add_argument("--idle-min", type=float, default=20)
    ap.add_argument("--repeat", type=int, default=5)
    args = ap.parse_args()

    token = os.environ.get("PROBE_ZONE_TOKEN", "")
    secret = os.environ.get("PROBE_SECRET", "")
    if not token:
        sys.exit("PROBE_ZONE_TOKEN 환경 변수가 필요하다(구역 QR 토큰)")
    rate = (args.concurrency / args.period) if args.concurrency > 1 else (1 / args.interval)
    if rate > 1.0 + 1e-9 and "localhost" not in args.base and "127.0.0.1" not in args.base:
        sys.exit(f"평균 {rate:.2f}건/초는 Vercel 운영 주소에 너무 많다(1건/초 이하, SPEC 0-5)")

    all_rows = []
    if args.cold:
        all_rows = run_cold(args, token, secret)
    else:
        for name in args.paths.split(","):
            print(f"[{name}] c={args.concurrency} n={args.n} …", flush=True)
            rows = run_bursts(args, name, token, secret) if args.concurrency > 1 else run_sequential(args, name, token, secret)
            write(rows, args.out)
            all_rows += rows
            print(json.dumps({name: summarize(rows)[name]}, ensure_ascii=False), flush=True)
    print("SUMMARY " + json.dumps(summarize(all_rows), ensure_ascii=False))
    if not args.cold:
        base = os.path.splitext(args.out)[0]
        with open(base + "_summary.json", "a") as f:
            f.write(json.dumps({"label": args.label, "concurrency": args.concurrency, "fresh": args.fresh,
                                "summary": summarize(all_rows)}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
