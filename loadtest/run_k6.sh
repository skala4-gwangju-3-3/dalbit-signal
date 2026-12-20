#!/usr/bin/env bash
# 부하 시험(로컬 uvicorn 4워커 → 운영 Supabase). Vercel에는 걸지 않는다. AI_MODE=mock(유료 AI 호출 없음).
#   사용: loadtest/run_k6.sh <라벨> [VUS=150] [DUR_S=300]
# 결과: loadtest/results/2026-12-16/tuning/k6_<라벨>_summary.json, _out.txt, _pgstat.csv
# 끝나면 이번 시험 신고([부하])를 is_test·보관 처리하고, 띄운 uvicorn을 끈다(자기 프로세스만).
set -euo pipefail
LABEL="${1:?라벨}"; VUS="${2:-150}"; DUR_S="${3:-300}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/loadtest/results/2026-12-16/tuning"; mkdir -p "$OUT"
APP_ROOT="$ROOT"
SECRETS_ENV="${DALBIT_SECRETS:-$APP_ROOT/.env}"   # 비밀 파일(.env) 경로. 없으면 저장소 루트의 .env
SECRETS="$(dirname "$(realpath "$SECRETS_ENV")")"  # generated.env·demo_accounts.env 는 같은 폴더에서 찾는다
set -a; source "$SECRETS_ENV"; source "$SECRETS/generated.env"; set +a
# 운영 DB 가드: 원격(운영) DB 정보가 있으면 ALLOW_PROD_DB_TESTS=1 없이는 DB 에 닿기 전에 중단한다(종료 코드 2)
python3 "$ROOT/scripts/prod_guard.py" || exit 2
# 시연 계정 파일은 셸 확장 없이 그대로 읽는다(비밀번호의 특수 문자 보호, conftest._load 와 같은 규칙)
while IFS= read -r line; do
  [[ -z "$line" || "$line" == \#* || "$line" != *=* ]] && continue
  k="${line%%=*}"; v="${line#*=}"; v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
  export "$k=$v"
done < "$SECRETS/demo_accounts.env"
export PGPASSWORD="$SUPABASE_DB_PASSWORD"
PSQL=(psql "host=$SUPABASE_POOLER_HOST port=5432 dbname=postgres user=postgres.$SUPABASE_PROJECT_REF sslmode=require" -X -q -At -v ON_ERROR_STOP=1)
START_TS="$("${PSQL[@]}" -c "select now()")"
QRS="$("${PSQL[@]}" -c "select string_agg(qr_token, ',' order by id) from (select id, qr_token from app.zones where accepting order by id limit 4) z")"

# TRUST_PROXY_HEADERS=1: 이 로컬 uvicorn(127.0.0.1)만 X-Real-IP 를 믿는다. k6 가 시민(VU)마다 다른 IP 를 보내 같은 IP 10분 20대 한도에 걸리지 않게 한다.
export APP_ENV=local AI_MODE=mock AI_ENV=ci TRUST_PROXY_HEADERS=1
( cd "$ROOT/api" && exec uv run uvicorn app.main:app --host 127.0.0.1 --port 8765 --workers 4 --log-level warning ) > "$OUT/k6_${LABEL}_uvicorn.log" 2>&1 &
UV=$!
trap 'kill $UV 2>/dev/null || true; wait $UV 2>/dev/null || true' EXIT
for i in $(seq 1 60); do curl -fsS http://127.0.0.1:8765/api/health >/dev/null 2>&1 && break; sleep 1; done
# 예열(풀 연결)
for i in $(seq 1 8); do curl -fsS -o /dev/null http://127.0.0.1:8765/api/health || true; done

# DB 연결·잠금 대기 표본(15초마다)
( echo "ts,total,active,idle,waiting_lock,dalbit_api"; while true; do
    "${PSQL[@]}" -F, -c "select to_char(now(),'HH24:MI:SS'), count(*), count(*) filter (where state='active'), count(*) filter (where state='idle'), count(*) filter (where wait_event_type='Lock'), count(*) filter (where application_name='dalbit-api') from pg_stat_activity where datname='postgres'" || true
    sleep 15; done ) > "$OUT/k6_${LABEL}_pgstat.csv" 2>/dev/null &
PG=$!
trap 'kill $PG 2>/dev/null || true; kill $UV 2>/dev/null || true; wait $UV 2>/dev/null || true' EXIT

set +e
# 요약은 k6_load.js 의 handleSummary 가 setup 세션을 뺀 것만 쓴다(--summary-export 는 세션 값이 섞여 나가서 쓰지 않는다)
BASE=http://127.0.0.1:8765 QRS="$QRS" VUS="$VUS" DUR_S="$DUR_S" SUMMARY_OUT="$OUT/k6_${LABEL}_summary.json" k6 run --quiet \
  "$ROOT/loadtest/k6_load.js" > "$OUT/k6_${LABEL}_out.txt" 2>&1
RC=$?
set -e
kill $PG 2>/dev/null || true

# 정리 + 중복 생성 확인(같은 멱등 키로 2건 이상 = 0이어야 함)
"${PSQL[@]}" -c "select 'created', count(*), 'dup_keys', (select count(*) from (select idempotency_key from app.reports where created_at >= '$START_TS' group by 1 having count(*) > 1) d) from app.reports where created_at >= '$START_TS' and text_masked like '[부하]%'" | tee "$OUT/k6_${LABEL}_db.txt"
"${PSQL[@]}" -c "update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where created_at >= '$START_TS' and text_masked like '[부하]%')"
"${PSQL[@]}" -c "update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where created_at >= '$START_TS' and text_masked like '[부하]%'"
echo "k6 rc=$RC" | tee -a "$OUT/k6_${LABEL}_db.txt"
# 결과 폴더에 세션 값이 남지 않았는지 확인한다(값은 찍지 않는다). 결과 파일은 .gitignore 로 추적되지 않는다
bash "$ROOT/scripts/scan_secrets_in_results.sh" "$OUT" || echo "경고: 결과 파일에 세션 값이 있다 — 커밋하지 않는다" >&2
tail -60 "$OUT/k6_${LABEL}_out.txt"
# k6 임계값을 못 넘기면(RC≠0) 이 스크립트도 실패로 끝낸다(예전에는 항상 0)
exit "$RC"
