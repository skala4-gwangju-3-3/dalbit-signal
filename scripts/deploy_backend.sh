#!/usr/bin/env bash
# 백엔드를 운영 주소에 배포한다. web/ 은 작업 중인 파일이 아니라 git HEAD(커밋된 판)를 그대로 쓴다
# (프론트 작업자의 미완성 코드가 운영에 나가지 않게). GitHub 없이 로컬 폴더에서 vercel deploy.
# 올리기 전에 scripts/_deploy_guard.sh 가 확인한다: api/ 가 깨끗한지 · HEAD 가 origin/main(아니면 사람이 확인) · 커밋 표식. 우회는 그 파일 머리말.
#   사용: scripts/deploy_backend.sh            (--prod 배포)   DEPLOY_DRY_RUN=1 이면 확인만
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/_deploy_guard.sh
deploy_guard backend
ROOT="$(pwd)"
# 배포물을 모을 폴더: 매번 새로 만드는 0700 임시 폴더(고정 /tmp 경로는 같은 PC 의 다른 사용자가 미리 만들어 둘 수 있다). 끝나면 지운다
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/web" "$STAGE/.vercel"
git archive HEAD web | tar -x -C "$STAGE"
rsync -a --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' --exclude '.ruff_cache' --exclude '.mypy_cache' --exclude 'tests' --exclude '.schemathesis' --exclude '.env*' --exclude '*.env' --exclude '*.pem' --exclude '*.key' --exclude 'credentials*.json' --exclude '*service-account*.json' --exclude 'id_rsa*' --exclude '*.p12' api "$STAGE/"
cp vercel.json "$STAGE/vercel.json"
cp .vercel/project.json "$STAGE/.vercel/project.json"
deploy_report_ignored "$STAGE"
cd "$STAGE"
vercel deploy --prod --yes "${DEPLOY_ARGS[@]}" 2>&1 | tail -15
