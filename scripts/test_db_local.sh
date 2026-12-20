#!/usr/bin/env bash
# 로컬 DB 로 api 통합 시험을 돌린다(운영 DB·운영 Supabase 에 접속하지 않는다).
# 준비물: docker, psql, uv.   사용: scripts/test_db_local.sh [up|apply|seed|test|down|all] [pytest 인자...]   (기본 all)
#   up     postgis 가 든 Supabase postgres 이미지를 127.0.0.1:$PORT 에 띄운다
#   apply  supabase/migrations/*.sql 을 이름순으로 그대로 적용(우회 없음. 0102a 는 alt/ 에 있어 대상이 아니고, 0102b 는 placeholder 경계면 덮음 검사를 건너뛴다)
#   seed   가짜 Auth(scripts/fake_gotrue.py)를 띄우고 시연 계정·근무표를 넣는다
#   test   DATABASE_URL=127.0.0.1 로 pytest(운영 비밀은 모두 지운다, AI_MODE=mock)
#   down   이 스크립트가 띄운 컨테이너·가짜 Auth 만 지운다
#   statedir  상태 폴더(.env·auth.pid)의 경로를 출력한다(검사 포함)
#   cleanenv  비밀을 지운 뒤 남는 환경을 출력한다(scripts/tests 가 확인한다)
# 환경: NAME(컨테이너 이름, 기본 dalbit-test-db) PORT(기본 54329) IMAGE
# 날씨·유동인구·상권 실경계가 필요한 시험은 새 DB 에 데이터가 없어 건너뛴다(적재했다면 DALBIT_HAS_DATA=1).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"; NAME="${NAME:-dalbit-test-db}"; PORT="${PORT:-54329}"; GPORT=$((PORT + 10000))
IMAGE="${IMAGE:-public.ecr.aws/supabase/postgres:17.6.1.043}"
# 상태 폴더(.env·auth.pid): 고정된 공용 경로 대신 사용자별 0700 폴더를 쓴다. 다른 사용자가 심볼릭 링크·폴더를 미리 심어
# 덮어쓰기·auth.pid 기반 kill·환경변수 주입을 하지 못하게, 내 소유·링크 아님·0700 이 아니면 중단한다.
[[ "$NAME" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "NAME 은 영문·숫자·._- 만(첫 글자는 영문·숫자)" >&2; exit 2; }
private_dir() {  # $1 = 만들거나 확인할 폴더
  [ -L "$1" ] && { echo "상태 폴더가 심볼릭 링크라 중단: $1" >&2; exit 3; }
  [ -d "$1" ] || mkdir -m 700 "$1" 2>/dev/null || true
  if [ -L "$1" ] || [ ! -d "$1" ] || [ ! -O "$1" ] || [ "$(ls -ld "$1" | cut -c1-10)" != "drwx------" ]; then
    echo "상태 폴더가 내 소유의 0700 폴더가 아니라 중단: $1" >&2; exit 3
  fi
}
BASE="${TMPDIR:-/tmp}/dalbit-test-$(id -u)"; private_dir "$BASE"
STATE="$BASE/$NAME"; private_dir "$STATE"
export PGPASSWORD=pw
PSQL=(psql -h 127.0.0.1 -p "$PORT" -U postgres -d postgres -X -q -v ON_ERROR_STOP=1)
DBURL="postgresql://postgres:pw@127.0.0.1:$PORT/postgres"
CMD="${1:-all}"; [ $# -gt 0 ] && shift

# 운영 비밀·운영 동작 값(APP_ENV·VERCEL*·TRUST_PROXY_HEADERS·서명 비밀 포함)이 들어 있을 수 있는 환경 변수를 모두 지우고 AI 는 mock 으로 실행한다.
# 목록은 scripts/_env_clean.sh (ci_local.sh 와 같이 쓴다).
source "$ROOT/scripts/_env_clean.sh"
clean() { clean_run "$@"; }
up() {
  docker ps -a --format '{{.Names}}' | grep -qx "$NAME" || docker run -d --name "$NAME" -p "127.0.0.1:$PORT:5432" -e POSTGRES_PASSWORD=pw "$IMAGE" >/dev/null
  for _ in $(seq 1 60); do "${PSQL[@]}" -c 'select 1' >/dev/null 2>&1 && { echo "DB 준비됨 127.0.0.1:$PORT"; return; }; sleep 1; done
  echo "DB 가 뜨지 않음" >&2; exit 1
}
apply() {
  # 하나라도 실패하면 그 자리에서 멈춘다(반쯤 적용된 DB 로 시험이 초록이 되지 않게). MIGRATIONS_DIR 로 폴더를 바꿀 수 있다(시험용).
  local f b
  for f in "${MIGRATIONS_DIR:-supabase/migrations}"/*.sql; do
    b=$(basename "$f")
    if "${PSQL[@]}" -f "$f" >/dev/null; then echo "OK   $b"; else echo "FAIL $b" >&2; exit 1; fi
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
down() {
  [ -f "$STATE/auth.pid" ] && kill "$(cat "$STATE/auth.pid")" 2>/dev/null || true
  # uv 가 띄운 자식 python 이 남아 다음 실행이 죽은 DB 를 보는 일을 막는다: 가짜 Auth 포트를 듣는 프로세스도 끝낸다
  local lp; lp=$(lsof -t -iTCP:"$GPORT" -sTCP:LISTEN 2>/dev/null || true); [ -n "$lp" ] && kill $lp 2>/dev/null || true
  docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$STATE"; echo "정리함: $NAME"
}
case "$CMD" in
  statedir) echo "$STATE";;
  cleanenv) clean env;;  # 시험용: 지운 뒤 남는 환경을 출력한다
  up) up;; apply) apply;; seed) seed;; test) run_tests "$@";; down) down;;
  all) up; apply; seed; run_tests "$@";;
  *) echo "사용: $0 up|apply|seed|test|down|all|statedir|cleanenv [pytest 인자]" >&2; exit 2;;
esac
