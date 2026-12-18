#!/usr/bin/env bash
# 로컬에서 FastAPI를 띄운다(실제 Supabase 풀러 6543). 비밀값은 파일에서 읽고 찍지 않는다.
#   사용: scripts/run_api_local.sh [포트=8000] [워커=1]
set -euo pipefail
APP_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SECRETS_ENV="${DALBIT_SECRETS:-$APP_ROOT/.env}"   # 비밀 파일(.env) 경로. 없으면 저장소 루트의 .env
SECRETS="$(dirname "$(realpath "$SECRETS_ENV")")"  # generated.env·demo_accounts.env 는 같은 폴더에서 찾는다
set -a; source "$SECRETS_ENV"; [ -f "$SECRETS/generated.env" ] && source "$SECRETS/generated.env"; set +a
export APP_ENV="${APP_ENV:-local}"
cd "$(dirname "$0")/../api"
exec uv run uvicorn app.main:app --host 127.0.0.1 --port "${1:-8000}" --workers "${2:-1}"
