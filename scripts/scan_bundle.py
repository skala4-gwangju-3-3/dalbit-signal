#!/usr/bin/env python3
"""배포된 브라우저 번들(HTML + /_next/static 의 JS·CSS)에 서버 전용 비밀 이름·값이 있는지 검사한다.

- 비밀 값은 비밀 파일(.env, 위치는 DALBIT_SECRETS)과 같은 폴더의 {generated.env,demo_accounts.env} 에서 읽어 대조만 하고 찍지 않는다.
- NEXT_PUBLIC_* 값(브라우저로 가는 것이 정상)은 값 대조에서 뺀다. 이름 대조는 서버 전용 이름만 한다.
사용: python3 scripts/scan_bundle.py [--base https://dalbit-signal.vercel.app]
종료 코드: 0 = 통과, 1 = 발견.
"""
from __future__ import annotations

import argparse
import os
import re
import ssl
import sys
import urllib.request
from pathlib import Path

# 비밀 파일(.env) 경로: DALBIT_SECRETS, 없으면 저장소 루트의 .env. generated.env 등은 같은 폴더에서 찾는다.
SECRETS_ENV = Path(os.environ.get("DALBIT_SECRETS") or Path(__file__).resolve().parents[1] / ".env")
SECRETS = SECRETS_ENV.resolve().parent
PAGES = ["/login", "/about/data", "/ops", "/ops/signal", "/ops/system", "/ops/print/qr", "/m", "/r/x", "/s/x?t=x", "/try"]
SERVER_NAMES = [
    "SEOUL_OPENAPI_KEY", "SEOUL_SUBWAY_API_KEY", "KMA_SERVICE_KEY", "KAKAO_REST_API_KEY", "SUPABASE_PROJECT_REF",
    "SUPABASE_URL", "SUPABASE_DB_PASSWORD", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_PUBLISHABLE_KEY",
    "SUPABASE_POOLER_HOST", "JEV_API_KEY", "OPENAI_API_KEY", "DATABASE_URL", "SESSION_ENC_KEY", "STATUS_TOKEN_SECRET",
    "DEVICE_HASH_SECRET", "TEAM_DEVICE_SIGNING_SECRET", "INTERNAL_CRON_SECRET", "service_role",
]
ASSET = re.compile(r"""/_next/static/[A-Za-z0-9_\-./~%]+?\.(?:js|css)""")


def load_values() -> dict[str, str]:
    out: dict[str, str] = {}
    for name in (".env", "generated.env", "demo_accounts.env"):
        f = SECRETS_ENV if name == ".env" else SECRETS / name
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip("\"'")
            if k.startswith("NEXT_PUBLIC_") or len(v) < 8:
                continue
            out[f"{name}:{k}"] = v
    return out


def _ctx() -> ssl.SSLContext:
    try:
        import certifi  # api/.venv 에 있다(httpx 의존)

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


CTX = _ctx()


COOKIE: str = ""


def fetch(url: str) -> str:
    headers = {"User-Agent": "dalbit-bundle-scan"}
    if COOKIE:
        headers["Cookie"] = COOKIE
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:  # noqa: S310 (고정 주소)
        return r.read().decode("utf-8", "replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://dalbit-signal.vercel.app")
    ap.add_argument(
        "--state",
        help="Playwright storageState(JSON). 직원 화면(/ops·/m)은 로그인 쿠키가 없으면 /login 으로 넘어가서 청크를 못 본다",
    )
    a = ap.parse_args()
    global COOKIE
    if a.state:
        import json

        COOKIE = "; ".join(f"{c['name']}={c['value']}" for c in json.load(open(a.state, encoding="utf-8"))["cookies"])
    docs: dict[str, str] = {}
    queue: list[str] = []
    for p in PAGES:
        html = fetch(a.base + p)
        docs[p] = html
        queue += ASSET.findall(html)
    seen: set[str] = set()
    while queue:
        u = queue.pop()
        if u in seen:
            continue
        seen.add(u)
        try:
            body = fetch(a.base + u)
        except Exception as e:  # noqa: BLE001
            print(f"받기 실패 {u}: {e.__class__.__name__}")
            continue
        docs[u] = body
        queue += [x for x in ASSET.findall(body) if x not in seen]
        # 청크 이름만 들어 있는 경우(static/chunks/<hash>.js)
        chunks = re.findall(r"static/chunks/[A-Za-z0-9_\-./]+?\.js", body)
        queue += ["/_next/" + x for x in chunks if "/_next/" + x not in seen]
    values = load_values()
    bad = 0
    for name in SERVER_NAMES:
        hits = [k for k, v in docs.items() if name in v]
        if hits:
            bad += 1
            print(f"이름 발견: {name} ← {hits[:3]}")
    for label, v in values.items():
        hits = [k for k, d in docs.items() if v in d]
        if hits:
            bad += 1
            print(f"값 발견: {label} ← {hits[:3]}")  # 값 자체는 찍지 않는다
    js = sum(1 for k in docs if k.endswith(".js"))
    print(f"검사 문서 {len(docs)}개(HTML {len(PAGES)}, JS {js}), 서버 이름 {len(SERVER_NAMES)}종, 비밀 값 {len(values)}개 대조 → 발견 {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
