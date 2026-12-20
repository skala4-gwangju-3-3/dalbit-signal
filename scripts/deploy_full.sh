#!/usr/bin/env bash
# 웹 + API 를 운영 주소에 함께 배포한다. deploy_backend.sh 와 달리 web/ 도 **작업 트리**를 쓴다.
# 올리기 전에 scripts/_deploy_guard.sh 가 확인한다: 깨끗한 트리 · HEAD 가 origin/main(아니면 사람이 확인) · 커밋 표식. 우회 방법은 그 파일 머리말.
# 게이트(lint·typecheck·test·build·pytest)는 DEPLOY_RUN_CI=1 일 때만 이 스크립트가 돌린다(scripts/ci_local.sh). 기본은 돌리지 않는다.
# GitHub 없이 로컬 폴더에서 vercel deploy. 값은 Vercel 환경 변수(vercel env)에서 온다.
#   사용: scripts/deploy_full.sh            (--prod 배포)   DEPLOY_DRY_RUN=1 이면 확인만
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/_deploy_guard.sh
deploy_guard full
# 배포물을 모을 폴더: 매번 새로 만드는 0700 임시 폴더(고정 /tmp 경로는 같은 PC 의 다른 사용자가 미리 만들어 둘 수 있다). 끝나면 지운다
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/.vercel"
rsync -a \
  --exclude 'node_modules' --exclude '.next' --exclude 'test-results' --exclude 'playwright-report' \
  --exclude 'tsconfig.tsbuildinfo' --exclude 'public/mockServiceWorker.js' --exclude '.env*' --exclude '*.env' --exclude '*.pem' --exclude '*.key' --exclude 'credentials*.json' --exclude '*service-account*.json' --exclude 'id_rsa*' --exclude '*.p12' \
  web "$STAGE/"
rsync -a --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' --exclude '.ruff_cache' \
  --exclude '.mypy_cache' --exclude 'tests' --exclude '.schemathesis' --exclude '.env*' --exclude '*.env' --exclude '*.pem' --exclude '*.key' --exclude 'credentials*.json' --exclude '*service-account*.json' --exclude 'id_rsa*' --exclude '*.p12' api "$STAGE/"
# 목 데이터가 운영 번들에 들어가지 않게 비운다(빌드 때 prebuild 도 같은 일을 한다)
printf '{"routes":[],"responses":[],"files":{}}' > "$STAGE/web/src/mocks/fixtures.json"
cp vercel.json "$STAGE/vercel.json"
cp .vercel/project.json "$STAGE/.vercel/project.json"
deploy_report_ignored "$STAGE"
cd "$STAGE"
vercel deploy --prod --yes "${DEPLOY_ARGS[@]}" 2>&1 | tail -15
