#!/usr/bin/env bash
# 로컬 기준 CI(GitHub Actions 없음). 위에서 아래로 실패하면 멈춘다.
#   사용: scripts/ci_local.sh            (DB·배포 주소에는 닿지 않는 검사만)
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== 계약 검사";   [ -x tools/.venv/bin/python ] && tools/.venv/bin/python tools/validate_contract.py || echo "(tools/.venv 없음: 건너뜀)"
echo "== API 린트·시험"; (cd api && uv run ruff check . && uv run pytest -q)
echo "== 운영 도구 시험"; (cd api && uv run pytest -q ../scripts/tests)
echo "== 웹 타입·빌드";  (cd web && npm run typecheck && npm run build)
echo "== 비밀 검사";    gitleaks detect --source . --no-git --redact
echo "OK"
