#!/usr/bin/env python3
"""loadtest/results/<날짜>/probe_*.csv 에서 표를 만든다(마크다운). 사용: python3 loadtest/analyze.py loadtest/results/2026-12-16"""
import csv
import glob
import os
import sys
from collections import defaultdict


def pct(vals, p):
    s = sorted(vals)
    if not s:
        return float("nan")
    k = (len(s) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def main(d):
    groups = defaultdict(list)
    for f in sorted(glob.glob(os.path.join(d, "probe_*.csv"))):
        for r in csv.DictReader(open(f, newline="")):
            groups[(os.path.basename(f), r["label"], r["path"], r["concurrency"])].append(r)
    print("| 파일 | 라벨 | 경로 | 동시 | n | 오류 | p50 | p95 | p99 | max | db p50 | db p95 | 캐시 HIT | 리전 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for (f, label, path, conc), rs in groups.items():
        ok = [r for r in rs if r["status"] in ("200", "201")]
        t = [float(r["total_ms"]) for r in ok]
        db = [float(r["db_ms"]) for r in ok if r["db_ms"]]
        hit = sum(1 for r in ok if r["vercel_cache"] == "HIT")
        regs = ",".join(sorted({r["vercel_region"] for r in rs}))
        print(f"| {f} | {label} | {path} | {conc} | {len(rs)} | {len(rs) - len(ok)} | {pct(t, 50):.0f} | {pct(t, 95):.0f} | {pct(t, 99):.0f} | "
              f"{max(t) if t else float('nan'):.0f} | {pct(db, 50) if db else float('nan'):.1f} | {pct(db, 95) if db else float('nan'):.1f} | {hit} | {regs} |")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "loadtest/results/2026-12-16")
