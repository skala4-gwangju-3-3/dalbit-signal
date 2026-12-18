#!/usr/bin/env bash
# 기상청 예보 1회 채우기. 비밀값은 파일에서 읽고 찍지 않는다. 배포 스크립트가 아니다(운영 DB에 행만 넣는다).
set -euo pipefail
APP_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SECRETS_ENV="${DALBIT_SECRETS:-$APP_ROOT/.env}"   # 비밀 파일(.env) 경로. 없으면 저장소 루트의 .env
SECRETS="$(dirname "$(realpath "$SECRETS_ENV")")"  # generated.env·demo_accounts.env 는 같은 폴더에서 찾는다
set -a; source "$SECRETS_ENV"; [ -f "$SECRETS/generated.env" ] && source "$SECRETS/generated.env"; set +a
export APP_ENV="${APP_ENV:-local}"
cd "$(dirname "$0")/../api"
exec uv run python ../scripts/fill_kma_once.py
