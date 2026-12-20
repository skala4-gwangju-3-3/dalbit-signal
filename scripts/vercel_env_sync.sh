#!/usr/bin/env bash
# 운영(production) 환경 변수를 Vercel 에 넣는다. 값은 비밀 파일에서 읽어 stdin 으로만 넘긴다(화면·인자에 안 나온다).
#   사용: scripts/vercel_env_sync.sh NAME [NAME...]      (없으면 add, 이미 있으면 update 로 제자리에서 바꾼다. 지우지 않는다 →
#         중간에 실패해도 변수가 빈 채로 끝나지 않는다. 값은 비밀 파일에 그대로 있으니 같은 명령을 다시 실행하면 된다)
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
  # add 가 되면 새 변수. add 가 안 되면(이미 있음 등) update 로 값만 바꾼다. 둘 다 안 되면 기존 값은 그대로 두고 멈춘다(예전: rm 뒤 add 실패 → 변수가 사라져 다음 배포에서 직원 인증 500).
  if printf %s "$val" | vercel env add "$name" production >/dev/null 2>&1; then
    echo "넣음: $name"
  elif printf %s "$val" | vercel env update "$name" production --yes >/dev/null 2>&1; then
    echo "바꿈: $name"
  else
    echo "실패: $name — 기존 값은 그대로다(지우지 않았다). 같은 명령을 다시 실행한다" >&2; exit 1
  fi
done
