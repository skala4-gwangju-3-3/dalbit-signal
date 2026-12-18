#!/usr/bin/env bash
# 0단계 측정 실행기. 비밀값은 파일에서 읽고 찍지 않는다. 사용: loadtest/run_stage0.sh <단계> [label]
#   smoke | c1 | c10 | cold
set -euo pipefail
cd "$(dirname "$0")/.."
APP_ROOT="$PWD"
SECRETS_ENV="${DALBIT_SECRETS:-$APP_ROOT/.env}"   # 비밀 파일(.env) 경로. 없으면 저장소 루트의 .env
SECRETS="$(dirname "$(realpath "$SECRETS_ENV")")"  # generated.env·demo_accounts.env 는 같은 폴더에서 찾는다
set -a; source "$SECRETS_ENV"; source "$SECRETS/generated.env"; set +a
export PROBE_ZONE_TOKEN="$(tools/psql_supabase.sh session -Atc "select qr_token from app.zones where id='SS-2'")"
export PROBE_SECRET="$INTERNAL_CRON_SECRET"
BASE="${BASE:-https://dalbit-signal.vercel.app}"
LABEL="${2:-home}"
OUT="loadtest/results/2026-12-16/probe_${LABEL}"
case "$1" in
  smoke) python3 loadtest/probe.py --base "$BASE" --paths health,zone,zone_cached,post --n 3 --interval 1 --label smoke --out "loadtest/results/2026-12-16/smoke.csv" ;;
  c1)    python3 loadtest/probe.py --base "$BASE" --paths health,zone,zone_cached,post --n "${N:-100}" --interval 1.0 --concurrency 1 --label "$LABEL" --out "${OUT}_c1.csv" ;;
  c10)   python3 loadtest/probe.py --base "$BASE" --paths health,zone,zone_cached,post --n "${N:-100}" --concurrency 10 --period 10 --label "$LABEL" --out "${OUT}_c10.csv" ;;
  fresh) python3 loadtest/probe.py --base "$BASE" --paths health,zone --n 30 --interval 1.0 --fresh --label "${LABEL}-freshconn" --out "${OUT}_fresh.csv" ;;
  cold)  python3 loadtest/probe.py --base "$BASE" --cold --idle-min "${IDLE:-20}" --repeat "${REPEAT:-5}" --label "$LABEL" --out "${OUT}_cold.csv" ;;
esac
