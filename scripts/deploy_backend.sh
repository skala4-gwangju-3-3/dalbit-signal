#!/usr/bin/env bash
# 백엔드를 운영 주소에 배포한다. web/ 은 작업 중인 파일이 아니라 git HEAD(커밋된 판)를 그대로 쓴다
# (프론트 작업자의 미완성 코드가 운영에 나가지 않게). GitHub 없이 로컬 폴더에서 vercel deploy.
#   사용: scripts/deploy_backend.sh            (--prod 배포)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
STAGE="${TMPDIR:-/tmp}/dalbit-deploy-stage"
rm -r "$STAGE" 2>/dev/null || true
mkdir -p "$STAGE/web" "$STAGE/.vercel"
git archive HEAD web | tar -x -C "$STAGE"
rsync -a --exclude '.venv' --exclude '__pycache__' --exclude '.pytest_cache' --exclude '.ruff_cache' --exclude '.mypy_cache' --exclude 'tests' api "$STAGE/"
cp vercel.json "$STAGE/vercel.json"
cp .vercel/project.json "$STAGE/.vercel/project.json"
cd "$STAGE"
vercel deploy --prod --yes 2>&1 | tail -15
