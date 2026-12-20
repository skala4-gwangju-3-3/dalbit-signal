#!/usr/bin/env bash
# 로컬 기준 CI(GitHub Actions 없음). 위에서 아래로 실패하면 멈춘다. 운영 DB·배포 주소·비밀에는 닿지 않는다(모든 명령은 비밀을 지운 환경, AI_MODE=mock).
# 기본 단계 = .github/workflows/ci.yml 의 명령 + FIX3 게이트(DB 없는 검사 전부):
#   contract(openapi 문서 검사) · check_contract(계약↔구현) · ruff · mypy · pytest(DB 없음) · scriptstests(scripts/tests) · collector
#   web: web_prepare · lint · typecheck · vitest · smoke · build · analyze(번들 예산) · gitleaks
# 선택 단계(기본은 꺼짐):
#   --db          로컬 도커 DB 에 마이그레이션을 적용하고 api 전체 시험(scripts/test_db_local.sh all). 이름·포트는 NAME·PORT
#   --migrations  빈 DB 전체 적용·재적용·롤백 시험(scripts/check_migrations_fresh.sh, 도커)
#   --e2e         웹 e2e(mock). 포트는 E2E_PORT
# 사용: scripts/ci_local.sh [--list] [--only 단계[,단계…]] [--db] [--migrations] [--e2e]
#   --list  실행하지 않고 단계와 명령만 출력   --only  지정한 단계만(선택 단계 이름은 db·migrations·e2e)
# 환경: CI_CONTRACT_PY(계약 검사용 파이썬. 기본: tools/.venv·.venv 의 python, 없으면 uv 로 임시 환경)
#       CI_WEB_PORT(smoke 가 쓰는 포트, 기본 3000)   E2E_PORT(e2e 포트, 기본 3000)
# 종료 코드: 모든 단계 통과 0, 실패한 단계에서 멈추고 비-0.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
# shellcheck source=scripts/_env_clean.sh
source "$ROOT/scripts/_env_clean.sh"

LIST=0; ONLY=""; WITH_DB=0; WITH_MIG=0; WITH_E2E=0
while [ $# -gt 0 ]; do
  case "$1" in
    --list) LIST=1;; --db) WITH_DB=1;; --migrations) WITH_MIG=1;; --e2e) WITH_E2E=1;;
    --only) shift; ONLY="${1:?--only 뒤에 단계 이름}";;
    -h|--help) sed -n '2,15p' "$0"; exit 0;;
    *) echo "알 수 없는 인자: $1" >&2; exit 2;;
  esac
  shift
done

KNOWN=" contract check_contract ruff mypy pytest scriptstests collector web_prepare lint typecheck vitest smoke build analyze gitleaks db migrations e2e "
if [ -n "$ONLY" ]; then
  for s in ${ONLY//,/ }; do
    case "$KNOWN" in *" $s "*) ;; *) echo "알 수 없는 단계: $s (가능:$KNOWN)" >&2; exit 2;; esac
  done
fi
selected() {  # $1 = 단계 이름
  if [ -n "$ONLY" ]; then case ",$ONLY," in *",$1,"*) return 0;; *) return 1;; esac; fi
  case "$1" in db) [ "$WITH_DB" = 1 ];; migrations) [ "$WITH_MIG" = 1 ];; e2e) [ "$WITH_E2E" = 1 ];; *) return 0;; esac
}
# step 이름 작업폴더 명령... : --list 면 출력만, 아니면 실행한다(실패하면 set -e 로 멈춘다). 명령 앞에 clean_run 을 붙이면 비밀을 지운 환경에서 돈다.
step() {
  local name="$1" dir="$2" shown; shift 2
  selected "$name" || return 0
  shown="$*"
  if [ "$LIST" = 1 ]; then printf '[%s] (%s) %s\n' "$name" "$dir" "${shown#clean_run }"; return 0; fi
  echo "== $name"
  (cd "$dir" && "$@")
}

# 계약(openapi) 검사용 파이썬: CI_CONTRACT_PY → tools/.venv → .venv. 없으면 uv 로 임시 환경(의존성은 tools/requirements.txt).
# 검사가 실패하면 그대로 실패한다(예전의 `|| echo 건너뜀` 은 실패를 통과로 바꿨다).
contract() {
  local py="${CI_CONTRACT_PY:-}"
  [ -z "$py" ] && [ -x tools/.venv/bin/python ] && py=tools/.venv/bin/python
  [ -z "$py" ] && [ -x .venv/bin/python ] && py=.venv/bin/python
  if [ -n "$py" ]; then clean_run "$py" tools/validate_contract.py
  else clean_run uv run --no-project --with-requirements tools/requirements.txt python tools/validate_contract.py; fi
}
if selected contract; then
  if [ "$LIST" = 1 ]; then echo '[contract] (.) ${CI_CONTRACT_PY:-tools/.venv·.venv 의 python, 없으면 uv 임시 환경} tools/validate_contract.py'
  else echo "== contract"; contract; fi
fi

step check_contract api       clean_run uv run python ../scripts/check_contract.py
step ruff           api       clean_run uv run ruff check .
step mypy           api       clean_run uv run mypy app
step pytest         api       clean_run uv run pytest -q
step scriptstests   api       clean_run uv run pytest -q ../scripts/tests
step collector      collector clean_run uv run pytest -q
step web_prepare    web       clean_run npm run prepare:mock
step lint           web       clean_run npm run lint
step typecheck      web       clean_run npm run typecheck
step vitest         web       clean_run npm test
step smoke          web       clean_run env "PORT=${CI_WEB_PORT:-3000}" npm run check:smoke
step build          web       clean_run npm run build
step analyze        web       clean_run npm run analyze
step gitleaks       .         gitleaks detect --source . --no-git --redact
step db             .         bash scripts/test_db_local.sh all
step migrations     .         bash scripts/check_migrations_fresh.sh
step e2e            web       clean_run env "E2E_PORT=${E2E_PORT:-3000}" npm run e2e
[ "$LIST" = 1 ] || echo "OK"
