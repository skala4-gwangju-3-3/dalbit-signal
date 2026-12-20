#!/usr/bin/env python3
"""모바일 Lighthouse(운영 주소, 3회 중앙값). Lighthouse 12 기본 모바일 설정(느린 4G·CPU 4배 감속 모의).

사용: cd api && uv run python ../loadtest/lighthouse.py --label before --out ../loadtest/results/2026-12-16/tuning/lh
- /r/<QR>(신고 화면)과 /s/<접수번호>?t=(내 신고) 두 화면. /s 용 신고는 [측정] 글로 하나 만들고 끝에 is_test·보관 처리한다.
- 실행: npx --yes lighthouse@12.8.2 <url>(버전 고정, 비밀을 지운 환경, cwd 는 loadtest/.lighthouse-run) --form-factor=mobile(기본) --only-categories=performance,accessibility,best-practices
- Chrome: 시스템 Google Chrome을 headless로 따로 띄운다(사용자 창과 무관).
원값 JSON은 --out 폴더에 남긴다. 접수 토큰이 든 /s 주소는 출력·요약에 가린다.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from tests import conftest  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
LH_PACKAGE = "lighthouse@12.8.2"  # 버전 고정(12 만 쓰면 npx 가 매번 새 12.x 를 받아 실행한다)
LH_CWD = Path(__file__).resolve().parent / ".lighthouse-run"  # 저장소 안 전용 폴더(.gitignore). 공용 temp 에서 실행하지 않는다
# lighthouse·npx 에 넘기는 환경: 이 이름만 통과시킨다(운영 비밀이 든 SUPABASE_*·DATABASE_URL·*SECRET*·*TOKEN* 등은 넘기지 않는다)
_ENV_ALLOW = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "NO_UPDATE_NOTIFIER")


def scrubbed_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    src = os.environ if environ is None else environ
    env = {k: v for k, v in src.items() if k in _ENV_ALLOW}
    env["CHROME_PATH"] = CHROME
    env["NO_UPDATE_NOTIFIER"] = "1"
    return env


def lighthouse_cmd(url: str, out: Path) -> list[str]:
    return ["npx", "--yes", LH_PACKAGE, url, "--quiet", "--output=json", f"--output-path={out}",
            "--only-categories=performance,accessibility,best-practices", "--chrome-flags=--headless=new --no-first-run --no-default-browser-check"]


def run_lh(url: str, out: Path) -> dict:
    LH_CWD.mkdir(parents=True, exist_ok=True)
    subprocess.run(lighthouse_cmd(url, out), check=True, env=scrubbed_env(), cwd=LH_CWD)
    d = json.loads(out.read_text(encoding="utf-8"))
    a = d["audits"]
    # 토큰 가리기(원값 파일에도)
    raw = out.read_text(encoding="utf-8")
    if "?t=" in url:
        raw = raw.replace(url.split("?t=")[1], "<token>")
    if "/r/" in url:  # QR 토큰도 저장소에 남기지 않는다
        raw = raw.replace(url.rsplit("/r/", 1)[1], "<SS-2-QR>")
    out.write_text(raw, encoding="utf-8")
    return {
        "perf": round(d["categories"]["performance"]["score"] * 100),
        "a11y": round(d["categories"]["accessibility"]["score"] * 100),
        "bp": round(d["categories"]["best-practices"]["score"] * 100),
        "lcp_ms": round(a["largest-contentful-paint"]["numericValue"]),
        "fcp_ms": round(a["first-contentful-paint"]["numericValue"]),
        "tbt_ms": round(a["total-blocking-time"]["numericValue"]),
        "cls": round(a["cumulative-layout-shift"]["numericValue"], 4),
        "si_ms": round(a["speed-index"]["numericValue"]),
        "transfer_kb": round(a["total-byte-weight"]["numericValue"] / 1024),
        "lh_version": d["lighthouseVersion"],
        "failed_a11y": [k for k, v in a.items() if v.get("score") == 0 and k in {r["id"] for r in d["categories"]["accessibility"]["auditRefs"]}],
        "failed_bp": [k for k, v in a.items() if v.get("score") == 0 and k in {r["id"] for r in d["categories"]["best-practices"]["auditRefs"]}],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://dalbit-signal.vercel.app")
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(conftest.session_dsn()) as conn:
        qr = conn.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()[0]  # type: ignore[index]
    r = httpx.post(a.base + "/api/v1/public/reports", json={"qr_token": qr, "text": "[측정] Lighthouse 화면 측정용", "lang": "ko"},
                   headers={"Idempotency-Key": str(uuid.uuid4()), "X-Requested-With": "dalbit-web"}, timeout=30)
    r.raise_for_status()
    code, tok = r.json()["public_code"], r.json()["status_token"]
    pages = {"r": f"{a.base}/r/{qr}", "s": f"{a.base}/s/{code}?t={tok}"}
    summary: dict = {}
    try:
        for name, url in pages.items():
            runs = []
            for i in range(a.runs):
                runs.append(run_lh(url, out / f"{a.label}_{name}_{i + 1}.json"))
                print(name, i + 1, {k: v for k, v in runs[-1].items() if not k.startswith("failed")}, flush=True)
            med = {k: statistics.median([x[k] for x in runs]) for k in ("perf", "a11y", "bp", "lcp_ms", "fcp_ms", "tbt_ms", "cls", "si_ms", "transfer_kb")}
            summary[name] = {"median": med, "runs": runs}
    finally:
        with psycopg.connect(conftest.session_dsn()) as conn:
            conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code = %s)", (code,))
            conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = %s", (code,))
    (out / f"{a.label}_summary.json").write_text(json.dumps({"label": a.label, "pages": {"r": "/r/<SS-2 QR>", "s": "/s/<측정 신고>?t=<token>"}, **summary}, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, v in summary.items():
        print("중앙값", name, v["median"], "a11y 실패", sorted({x for r in v["runs"] for x in r["failed_a11y"]}), "bp 실패", sorted({x for r in v["runs"] for x in r["failed_bp"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
