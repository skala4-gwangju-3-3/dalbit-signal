#!/usr/bin/env python3
"""시연 계정 6개(가게 3·당번 1·운영 1·자치구 1)를 Supabase Auth에 만들고 app.profiles에 역할을 넣는다. 멱등.

- 서비스 키(SUPABASE_SERVICE_ROLE_KEY)는 이 스크립트 실행 때만 쓴다(배포 환경에 넣지 않는다).
- 비밀번호는 새로 무작위로 만들어 R/본선준비/비밀/demo_accounts.env(권한 600, 저장소 밖)에만 쓴다. 화면에 찍지 않는다.
사용: cd api && uv run python ../scripts/seed_accounts.py [--rotate]   (--rotate: 이미 있는 계정도 비밀번호를 새로 만든다)
"""
from __future__ import annotations

import os
import secrets
import stat
import sys
from pathlib import Path
from urllib.parse import quote

import httpx
import psycopg

SECRETS = Path(os.environ.get("DALBIT_SECRETS", "<local>/secrets"))
ACCOUNTS = [
    ("merchant1", "merchant", 0, "성수 2구역 가게 A"),
    ("merchant2", "merchant", 1, "성수 2구역 가게 B"),
    ("merchant3", "merchant", 2, "성수 2구역 가게 C"),
    ("duty", "duty", None, "당번"),
    ("ops", "ops", None, "상인회 운영"),
    ("gu", "gu", None, "자치구 담당"),
]
DOMAIN = "dalbit-signal.vercel.app"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for f in (SECRETS / ".env",):
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip("\"'")
    return env


def main() -> int:
    rotate = "--rotate" in sys.argv
    env = load_env()
    url = env["SUPABASE_URL"].rstrip("/")
    svc = env["SUPABASE_SERVICE_ROLE_KEY"]
    hdr = {"apikey": svc, "Authorization": f"Bearer {svc}", "Content-Type": "application/json"}
    dsn = (f"postgresql://postgres.{env['SUPABASE_PROJECT_REF']}:{quote(env['SUPABASE_DB_PASSWORD'], safe='')}@{env['SUPABASE_POOLER_HOST']}:5432/postgres?sslmode=require")
    out_file = SECRETS / "demo_accounts.env"
    saved: dict[str, str] = {}
    if out_file.exists():
        for line in out_file.read_text().splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                saved[k] = v
    client = httpx.Client(timeout=20)
    users = client.get(f"{url}/auth/v1/admin/users", params={"per_page": 1000}, headers=hdr).json().get("users", [])
    by_email = {u["email"]: u for u in users}
    with psycopg.connect(dsn) as conn:
        stores = [r[0] for r in conn.execute("select id from app.stores where zone_id = 'SS-2' order by id")]
        for key, role, store_idx, name in ACCOUNTS:
            email = f"{key}@{DOMAIN}"
            pw = saved.get(f"DEMO_PASSWORD_{key}")
            existing = by_email.get(email)
            if existing is None:
                pw = pw or secrets.token_urlsafe(18)
                r = client.post(f"{url}/auth/v1/admin/users", headers=hdr, json={"email": email, "password": pw, "email_confirm": True})
                if r.status_code >= 300:
                    print(f"[{key}] 생성 실패 HTTP {r.status_code}")
                    return 1
                uid = r.json()["id"]
            else:
                uid = existing["id"]
                if rotate or not pw:
                    pw = secrets.token_urlsafe(18)
                    r = client.put(f"{url}/auth/v1/admin/users/{uid}", headers=hdr, json={"password": pw})
                    if r.status_code >= 300:
                        print(f"[{key}] 비밀번호 변경 실패 HTTP {r.status_code}")
                        return 1
            saved[f"DEMO_EMAIL_{key}"] = email
            saved[f"DEMO_PASSWORD_{key}"] = pw
            store_id = stores[store_idx] if store_idx is not None else None
            conn.execute(
                "insert into app.profiles (user_id, role, store_id, display_name) values (%s, %s::app.staff_role, %s, %s) "
                "on conflict (user_id) do update set role = excluded.role, store_id = excluded.store_id, display_name = excluded.display_name, active = true",
                (uid, role, store_id, name),
            )
            print(f"[{key}] {role} 준비됨")
        conn.commit()
    out_file.write_text("\n".join(f"{k}={v}" for k, v in saved.items()) + "\n")
    os.chmod(out_file, stat.S_IRUSR | stat.S_IWUSR)
    print("비밀번호는 demo_accounts.env(권한 600)에만 있다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
