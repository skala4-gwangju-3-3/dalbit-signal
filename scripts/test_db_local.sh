#!/usr/bin/env bash
# 로컬 DB 로 api 통합 시험을 돌린다(운영 DB·운영 Supabase 에 접속하지 않는다).
# 준비물: docker, psql, uv.   사용: scripts/test_db_local.sh [up|apply|seed|test|down|all] [pytest 인자...]   (기본 all)
#   up     postgis 가 든 Supabase postgres 이미지를 127.0.0.1:$PORT 에 띄운다
#   apply  supabase/migrations/*.sql 을 이름순으로 적용(0102a 는 0102b 와 택일이라 건너뛰고, 0102b 의 '상권 실경계 덮음' 검사는 새 DB 라 끈다)
#   seed   가짜 Auth(scripts/fake_gotrue.py)를 띄우고 시연 계정·근무표를 넣는다
#   test   DATABASE_URL=127.0.0.1 로 pytest(운영 비밀은 모두 지운다, AI_MODE=mock)
#   down   이 스크립트가 띄운 컨테이너·가짜 Auth 만 지운다
# 환경: NAME(컨테이너 이름, 기본 dalbit-test-db) PORT(기본 54329) IMAGE
# 날씨·유동인구·상권 실경계가 필요한 시험은 새 DB 에 데이터가 없어 건너뛴다(적재했다면 DALBIT_HAS_DATA=1).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"; NAME="${NAME:-dalbit-test-db}"; PORT="${PORT:-54329}"; GPORT=$((PORT + 10000))
IMAGE="${IMAGE:-public.ecr.aws/supabase/postgres:17.6.1.043}"
STATE="${TMPDIR:-/tmp}/dalbit-test-$NAME"; mkdir -p "$STATE"
export PGPASSWORD=pw
PSQL=(psql -h 127.0.0.1 -p "$PORT" -U postgres -d postgres -X -q -v ON_ERROR_STOP=1)
DBURL="postgresql://postgres:pw@127.0.0.1:$PORT/postgres"
CMD="${1:-all}"; [ $# -gt 0 ] && shift

# 운영 비밀이 들어 있을 수 있는 환경 변수를 모두 지우고 AI 는 mock 으로 실행한다.
clean() {
  local u=() n
  for n in $(env | cut -d= -f1 | grep -E '^(DEMO_|WEB_PUSH_|SESSION_ENC_KEY|INTERNAL_CRON_SECRET|SUPABASE_|OPENAI_|ANTHROPIC_|DALBIT_|DATABASE_URL|YJ_LOCAL_DB|MAIL_|KMA_|SEOUL_|JEV_|AI_|ALLOW_PROD)'); do u+=(-u "$n"); done
  env "${u[@]}" AI_MODE=mock "$@"
}
up() {
  docker ps -a --format '{{.Names}}' | grep -qx "$NAME" || docker run -d --name "$NAME" -p "127.0.0.1:$PORT:5432" -e POSTGRES_PASSWORD=pw "$IMAGE" >/dev/null
  for _ in $(seq 1 60); do "${PSQL[@]}" -c 'select 1' >/dev/null 2>&1 && { echo "DB 준비됨 127.0.0.1:$PORT"; return; }; sleep 1; done
  echo "DB 가 뜨지 않음" >&2; exit 1
}
apply() {
  for f in supabase/migrations/*.sql; do
    b=$(basename "$f"); [ "$b" = "0102a_zones_v2_geom.sql" ] && { echo "SKIP $b"; continue; }
    if [ "$b" = "0102b_zones_v2_geom_adj.sql" ]; then sed 's/if gap > 0.001 then/if false then/' "$f" > "$STATE/0102b.sql"; f="$STATE/0102b.sql"; fi
    "${PSQL[@]}" -f "$f" >/dev/null && echo "OK   $b"
  done
}
envfile() {
  cat > "$STATE/.env" <<E2
SUPABASE_URL=http://127.0.0.1:$GPORT
SUPABASE_PROJECT_REF=local
SUPABASE_SERVICE_ROLE_KEY=local-dummy
SUPABASE_ANON_KEY=local-dummy
SESSION_ENC_KEY=local-session-key-$NAME
INTERNAL_CRON_SECRET=local-cron-secret
E2
}
auth() {
  curl -s "http://127.0.0.1:$GPORT/auth/v1/.well-known/jwks.json" >/dev/null 2>&1 && return
  (cd api && nohup uv run python "$ROOT/scripts/fake_gotrue.py" "$GPORT" "$PORT" > "$STATE/auth.log" 2>&1 & echo $! > "$STATE/auth.pid"); sleep 3
}
seed() { envfile; auth; (cd api && clean env DALBIT_SECRETS="$STATE/.env" DATABASE_URL="$DBURL" uv run python ../scripts/seed_accounts.py --rotate); }
run_tests() {
  envfile; auth
  [[ "$DBURL" == *"@127.0.0.1:"* ]] || { echo "로컬 주소가 아님 — 중단" >&2; exit 3; }
  (cd api && clean env DALBIT_SECRETS="$STATE/.env" DATABASE_URL="$DBURL" DALBIT_TEST_PG="$DBURL" uv run pytest -q -rs "$@")
}
down() { [ -f "$STATE/auth.pid" ] && kill "$(cat "$STATE/auth.pid")" 2>/dev/null || true; docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$STATE"; echo "정리함: $NAME"; }
case "$CMD" in
  up) up;; apply) apply;; seed) seed;; test) run_tests "$@";; down) down;;
  all) up; apply; seed; run_tests "$@";;
  *) echo "사용: $0 up|apply|seed|test|down|all [pytest 인자]" >&2; exit 2;;
esac
