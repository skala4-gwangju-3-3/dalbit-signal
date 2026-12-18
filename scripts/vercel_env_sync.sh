#!/usr/bin/env bash
# 운영(production) 환경 변수를 Vercel 에 넣는다. 값은 비밀 파일에서 읽어 stdin 으로만 넘긴다(화면·인자에 안 나온다).
#   사용: scripts/vercel_env_sync.sh NAME [NAME...]      (이미 있으면 지우고 다시 넣는다)
#   서비스 키(SUPABASE_SERVICE_ROLE_KEY)는 배포 환경에 넣지 않는다(스크립트 전용).
set -euo pipefail
cd "$(dirname "$0")/.."
APP_ROOT="$PWD"
SECRETS_ENV="${DALBIT_SECRETS:-$APP_ROOT/.env}"   # 비밀 파일(.env) 경로. 없으면 저장소 루트의 .env
SECRETS="$(dirname "$(realpath "$SECRETS_ENV")")"  # generated.env·demo_accounts.env 는 같은 폴더에서 찾는다
set -a; source "$SECRETS_ENV"; [ -f "$SECRETS/generated.env" ] && source "$SECRETS/generated.env"; set +a
# 고정값(비밀 아님)
export AI_ENV="${AI_ENV:-prod}" AI_DAILY_CAP_USD="${AI_DAILY_CAP_USD:-0.50}" DATA_MODE="${DATA_MODE:-live}" APP_BASE_URL="https://dalbit-signal.vercel.app"
export AI_MODE="${AI_MODE:-mock}" APP_ENV="${APP_ENV:-prod}"
for name in "$@"; do
  if [ "$name" = "SUPABASE_SERVICE_ROLE_KEY" ]; then echo "거부: 서비스 키는 배포 환경에 넣지 않는다"; exit 1; fi
  val="${!name:-}"
  if [ -z "$val" ]; then echo "값 없음: $name"; exit 1; fi
  vercel env rm "$name" production --yes >/dev/null 2>&1 || true
  printf %s "$val" | vercel env add "$name" production >/dev/null
  echo "넣음: $name"
done
