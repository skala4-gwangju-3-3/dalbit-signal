#!/usr/bin/env python3
"""시연 계정 8개(가게 3·당번 3·운영 1·자치구 1)를 Supabase Auth에 만들고 app.profiles에 역할을 넣는다. 멱등.
당번 2명(duty2·duty3, 성수·건대 담당) 추가 + 이번 주 밤 근무 칸(성수·건대) + 시연 초기화용 settings.demo_duty.

- 서비스 키(SUPABASE_SERVICE_ROLE_KEY)는 이 스크립트 실행 때만 쓴다(배포 환경에 넣지 않는다).
- 비밀번호는 새로 무작위로 만들어 비밀 파일과 같은 폴더의 demo_accounts.env(O_EXCL 로 0600 생성, 저장소 밖. .gitignore 에도 있다)에만 쓴다. 화면에 찍지 않는다.
사용: cd api && uv run python ../scripts/seed_accounts.py [--rotate | --passwords-only] [--reactivate]
  --rotate: 이미 있는 계정도 비밀번호를 새로 만든다(프로필·근무표도 시드 값으로 맞춘다). --reactivate: 비활성으로 바꿔 둔 계정도 되살린다(없으면 비활성은 그대로).
  --passwords-only: 이미 있는 계정의 비밀번호만 새로 만든다. DB 에 접속하지 않고 프로필·근무표·roster_changes 를 건드리지 않는다(운영 비밀번호 교체용).
  새 비밀번호는 계정 하나를 바꾼 직후 파일에 쓴다 → 중간에 실패해도 이미 바뀐 계정의 비밀번호가 남는다(다시 실행하면 그 값을 쓰지 않고 다시 바꾸므로, 실패하면 같은 명령을 다시 실행한다).
"""
from __future__ import annotations

import contextlib
import os
import secrets
import stat
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
import psycopg
from psycopg.types.json import Jsonb

# 비밀 파일(.env) 경로: DALBIT_SECRETS, 없으면 저장소 루트의 .env. demo_accounts.env 는 같은 폴더에 쓴다.
SECRETS_ENV = Path(os.environ.get("DALBIT_SECRETS") or Path(__file__).resolve().parents[1] / ".env")
SECRETS = SECRETS_ENV.resolve().parent
ACCOUNTS = [
    ("merchant1", "merchant", 0, "성수 2구역 가게 A"),
    ("merchant2", "merchant", 1, "성수 2구역 가게 B"),
    ("merchant3", "merchant", 2, "성수 2구역 가게 C"),
    ("duty", "duty", None, "김하늘"),
    ("ops", "ops", None, "운영 담당자"),
    ("gu", "gu", None, "지자체 담당자"),
    ("duty2", "duty", None, "박서준"),  # 가상 이름. 성수·건대 담당(당번표)
    ("duty3", "duty", None, "최지우"),
]
AREAS = {"duty2": ["seongsu-cafe", "kondae"], "duty3": ["seongsu-cafe", "kondae"]}  # 없으면 표 기본값(운영 상권 전체)
ROSTER_AREAS = ("seongsu-cafe", "kondae")
# 밤 근무 칸(KST): (시작 시, 길이 시간, 주, 예비) — 예비는 다음 칸 사람으로 돌린다
NIGHT_SHIFTS = ((18, 4, "duty", "duty2"), (22, 4, "duty2", "duty3"), (2, 4, "duty3", "duty"))
KST = timezone(timedelta(hours=9))
DOMAIN = "dalbit-signal.vercel.app"


def write_secret_file(path: Path, text: str) -> None:
    """비밀 파일을 처음부터 0600 으로 쓴다. 같은 폴더의 새 파일을 O_EXCL 로 만들고 바꿔 끼운다(기존 링크·파일을 따라가지 않는다. umask 와 무관)."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def profile_upsert_sql(reactivate: bool) -> str:
    """프로필 upsert. 비활성(퇴사·정지) 계정은 --reactivate 가 있을 때만 되살린다."""
    return (
        "insert into app.profiles (user_id, role, store_id, display_name) values (%s, %s::app.staff_role, %s, %s) "
        "on conflict (user_id) do update set role = excluded.role, store_id = excluded.store_id, display_name = excluded.display_name"
        + (", active = true" if reactivate else "")
    )


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for f in (SECRETS_ENV,):
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip("\"'")
    return env


def main() -> int:
    passwords_only = "--passwords-only" in sys.argv
    rotate = "--rotate" in sys.argv or passwords_only
    reactivate = "--reactivate" in sys.argv
    env = load_env()
    url = env["SUPABASE_URL"].rstrip("/")
    svc = env["SUPABASE_SERVICE_ROLE_KEY"]
    hdr = {"apikey": svc, "Authorization": f"Bearer {svc}", "Content-Type": "application/json"}
    # 로컬 시험 DB(scripts/test_db_local.sh): DATABASE_URL 이 127.0.0.1 이면 그대로 쓴다
    local = os.environ.get("DATABASE_URL", "")
    dsn = "" if passwords_only else local if "@127.0.0.1" in local or "@localhost" in local else (f"postgresql://postgres.{env['SUPABASE_PROJECT_REF']}:{quote(env['SUPABASE_DB_PASSWORD'], safe='')}@{env['SUPABASE_POOLER_HOST']}:5432/postgres?sslmode=require")
    out_file = SECRETS / "demo_accounts.env"
    saved: dict[str, str] = {}
    if out_file.exists():
        for line in out_file.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                saved[k] = v
    client = httpx.Client(timeout=20)
    uids: dict[str, str] = {}
    changed = 0
    listed = client.get(f"{url}/auth/v1/admin/users", params={"per_page": 1000}, headers=hdr)
    if listed.status_code != 200:  # 키 오류·Auth 5xx 를 '계정 없음'으로 읽지 않는다
        print(f"Auth 계정 목록 조회 실패 HTTP {listed.status_code} — 서비스 키·주소를 확인한다. 아무것도 바꾸지 않았다.")
        return 1
    users = listed.json().get("users", [])
    by_email = {u["email"]: u for u in users}
    def persist() -> None:  # 계정 하나가 바뀔 때마다 파일에 쓴다(중간 실패에도 새 비밀번호를 잃지 않는다)
        write_secret_file(out_file, "\n".join(f"{k}={v}" for k, v in saved.items()) + "\n")

    with contextlib.nullcontext(None) if passwords_only else psycopg.connect(dsn) as conn:
        stores = [r[0] for r in conn.execute("select id from app.stores where zone_id = 'SS-2' order by id")] if conn is not None else []
        for key, role, store_idx, name in ACCOUNTS:
            email = f"{key}@{DOMAIN}"
            pw = saved.get(f"DEMO_PASSWORD_{key}")
            existing = by_email.get(email)
            if existing is None:
                if passwords_only:
                    print(f"[{key}] Auth 에 없음 — --passwords-only 는 만들지 않는다(건너뜀)")
                    continue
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
            persist()
            if conn is None:
                changed += 1
                print(f"[{key}] 비밀번호만 바꿈")
                continue
            store_id = stores[store_idx] if store_idx is not None else None
            conn.execute(profile_upsert_sql(reactivate), (uid, role, store_id, name))
            if key in AREAS:
                conn.execute("update app.profiles set area_ids = %s where user_id = %s", (AREAS[key], uid))
            uids[key] = str(uid)
            print(f"[{key}] {role} 준비됨")
        if conn is not None:
            # 시연 초기화(POST /api/v1/demo/reset)가 '지금부터 8시간' 칸을 만들 때 쓰는 주·예비(무대 휴대폰 = duty)
            conn.execute(
                "insert into app.settings (key, value, note) values ('demo_duty', %s, '시연 초기화 근무 칸: 주 당번·예비 당번 user_id') "
                "on conflict (key) do update set value = excluded.value, updated_at = now()",
                (Jsonb({"primary": uids["duty"], "backup": uids["duty2"]}),),
            )
            n = seed_roster(conn, uids)
            print(f"근무 칸 {n}개 넣음(겹치는 칸이 이미 있으면 건너뜀)")
            conn.commit()
    if passwords_only and not changed:
        print("--passwords-only: 바꾼 계정이 0개다. Auth 계정 이메일이 맞는지 확인한다(성공으로 끝내지 않는다).")
        return 1
    print("비밀번호는 demo_accounts.env(권한 600)에만 있다.")
    return 0


def seed_roster(conn: psycopg.Connection, uids: dict[str, str], today: date | None = None) -> int:
    """이번 주 밤(어제 밤 ~ 7일 뒤 밤) 성수·건대 근무 칸. 같은 상권에 겹치는 칸이 있으면 넣지 않는다(멱등)."""
    today = today or datetime.now(KST).date()
    n = 0
    for d in range(-1, 8):
        day = today + timedelta(days=d)
        for hour, length, who, backup in NIGHT_SHIFTS:
            base = day if hour >= 12 else day + timedelta(days=1)  # 02시 칸은 그 밤의 다음 날
            start = datetime(base.year, base.month, base.day, hour, tzinfo=KST)
            end = start + timedelta(hours=length)
            for area in ROSTER_AREAS:
                cur = conn.execute(
                    "insert into app.duty_roster (area_id, starts_at, ends_at, user_id, backup_user_id) select %s, %s, %s, %s, %s "
                    "where not exists (select 1 from app.duty_roster x where x.area_id = %s and x.starts_at < %s and x.ends_at > %s)",
                    (area, start, end, uids[who], uids[backup], area, end, start),
                )
                n += cur.rowcount
    if n == 0:  # 새로 넣은 칸이 없으면 변경 기록도 남기지 않는다(실행할 때마다 상권마다 한 줄씩 쌓이지 않게)
        return 0
    day0 = datetime(today.year, today.month, today.day, tzinfo=KST)
    for area in ROSTER_AREAS:
        conn.execute(
            "insert into app.roster_changes (area_id, from_at, to_at, reason, before_n, after_n) values (%s, %s, %s, 'seed', 0, %s)",
            (area, day0 - timedelta(days=1), day0 + timedelta(days=9), n // 2),
        )
    return n


if __name__ == "__main__":
    sys.exit(main())
