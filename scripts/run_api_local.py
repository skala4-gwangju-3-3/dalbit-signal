#!/usr/bin/env python3
"""윈도우·맥·리눅스 공통: .env를 읽어 FastAPI를 띄운다(run_api_local.sh와 같은 동작). 비밀값은 찍지 않는다.
사용: python scripts/run_api_local.py [포트=8000] [워커=1]   (DALBIT_SECRETS로 .env 경로 지정 가능)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
secrets_env = Path(os.environ.get("DALBIT_SECRETS") or ROOT / ".env")
if not secrets_env.exists():
    sys.exit(f".env 파일이 없습니다: {secrets_env} (.env.example을 복사해 값을 채우세요)")
env = dict(os.environ)
for f in (secrets_env, secrets_env.resolve().parent / "generated.env"):
    if not f.exists():
        continue
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip().strip("\"'")
env.setdefault("APP_ENV", "local")
port = sys.argv[1] if len(sys.argv) > 1 else "8000"
workers = sys.argv[2] if len(sys.argv) > 2 else "1"
sys.exit(subprocess.call(
    ["uv", "run", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", port, "--workers", workers],
    cwd=ROOT / "api", env=env,
))
