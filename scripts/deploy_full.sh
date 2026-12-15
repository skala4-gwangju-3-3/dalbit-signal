#!/usr/bin/env bash
# 웹 + API 를 운영 주소에 함께 배포한다(P4 통합부터). deploy_backend.sh 와 달리 web/ 도 **작업 트리**를 쓴다.
# 통합 시험을 통과한 판만 올린다: 실행 전에 web 의 lint·typecheck·test·build 와 api 의 pytest 가 통과해야 한다.
# GitHub 없이 로컬 폴더에서 vercel deploy. 값은 Vercel 환경 변수(vercel env)에서 온다.
#   사용: scripts/deploy_full.sh            (--prod 배포)
set -euo pipefail
cd "$(dirname "$0")/.."
STAGE="${TMPDIR:-/tmp}/dalbit-deploy-full"
rm -r "$STAGE" 2>/dev/null || true
mkdir -p "$STAGE/.vercel"
rsync -a \
  --exclude 'node_modules' --exclude '.next' --exclude 'test-results' --exclude 'playwright-report' \
  --exclude 'tsconfig.tsbuildinfo' --exclude 'public/mockServiceWorker.js' --exclude '.env*' \
  web "$STAGE/"
rsync -a --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' --exclude '.ruff_cache' \
  --exclude '.mypy_cache' --exclude 'tests' --exclude '.schemathesis' --exclude '.env*' api "$STAGE/"
# 목 데이터가 운영 번들에 들어가지 않게 비운다(빌드 때 prebuild 도 같은 일을 한다)
printf '{"routes":[],"responses":[],"files":{}}' > "$STAGE/web/src/mocks/fixtures.json"
cp vercel.json "$STAGE/vercel.json"
cp .vercel/project.json "$STAGE/.vercel/project.json"
cd "$STAGE"
vercel deploy --prod --yes 2>&1 | tail -15
