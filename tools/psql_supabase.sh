#!/usr/bin/env bash
# Supabase dalbit-signal 에 psql로 붙는다. 비밀값은 파일에서 읽고 화면에 찍지 않는다.
#   사용: tools/psql_supabase.sh [session|tx] [psql 인자...]
#   session = 풀러 5432(세션 모드, 마이그레이션·DDL용, 기본) / tx = 풀러 6543(트랜잭션 모드, 서버리스 앱과 같은 길)
#   비밀 파일(.env) 위치는 DALBIT_SECRETS 로 바꿀 수 있다(기본: 저장소 루트의 .env).
set -euo pipefail
SECRETS="${DALBIT_SECRETS:-$(cd "$(dirname "$0")/.." && pwd)/.env}"  # 기본: 저장소 루트의 .env
MODE="session"
if [[ "${1:-}" == "session" || "${1:-}" == "tx" ]]; then MODE="$1"; shift; fi
set -a; # shellcheck disable=SC1090
source "$SECRETS"; set +a
PORT=5432; [[ "$MODE" == "tx" ]] && PORT=6543
export PGPASSWORD="$SUPABASE_DB_PASSWORD"
exec psql "host=$SUPABASE_POOLER_HOST port=$PORT user=postgres.$SUPABASE_PROJECT_REF dbname=postgres sslmode=require application_name=dalbit-tools" "$@"
