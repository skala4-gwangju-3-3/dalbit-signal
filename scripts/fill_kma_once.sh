#!/usr/bin/env bash
# 기상청 예보 1회 채우기. 비밀값은 파일에서 읽고 찍지 않는다. 배포 스크립트가 아니다(운영 DB에 행만 넣는다).
set -euo pipefail
SECRETS="${DALBIT_SECRETS:-<local>/secrets}"
set -a; source "$SECRETS/.env"; [ -f "$SECRETS/generated.env" ] && source "$SECRETS/generated.env"; set +a
export APP_ENV="${APP_ENV:-local}"
cd "$(dirname "$0")/../api"
exec uv run python ../scripts/fill_kma_once.py
