#!/usr/bin/env bash
# 빈 DB 전체 적용 시험: supabase/migrations/*.sql 을 번호순으로 그대로(우회 없이) 새 Postgres 에 적용한다.
#   사용: scripts/check_migrations_fresh.sh [컨테이너이름] [--keep]
#   - 로컬 도커 Postgres 컨테이너만 쓴다(포트 공개 없음, docker exec 로 접근). 운영 DB·비밀·네트워크 접속 없음.
#   - 끝나면(성공·실패 모두) 이 스크립트가 만든 컨테이너를 지운다. --keep 이면 남긴다.
#   - 확인: ① 모든 마이그레이션 성공 ② 같은 파일을 한 번 더 적용해도 성공(0102b·0103·0105·0108 멱등)
#           ③ supabase/tests/post_apply_check.sql 실행 + 핵심 수치 ④ settings.signal.weather.precip = 0.9
#   - 적용 이력 표가 없으므로(운영도 psql 로 직접 적용) 이 시험이 '번호순 일괄 적용 가능'을 보증한다.
#   - supabase/migrations/alt/ 는 택일 파일이라 적용하지 않는다(supabase CLI 도 하위 폴더는 읽지 않는다).
set -uo pipefail
cd "$(dirname "$0")/.."
NAME="${1:-dalbit-migfresh-$$}"; KEEP=0; [ "${2:-}" = "--keep" ] && KEEP=1
IMAGE="${IMAGE:-public.ecr.aws/supabase/postgres:17.6.1.043}"
CREATED=0
POSTAPPLY="$(mktemp)"  # 0600 새 임시 파일(고정 /tmp 경로를 쓰지 않는다)
cleanup() { rm -f "$POSTAPPLY"; [ "$CREATED" = 1 ] && [ "$KEEP" = 0 ] && docker rm -f "$NAME" >/dev/null 2>&1; }
trap cleanup EXIT
psqlc() { docker exec -i -e PGPASSWORD=pw "$NAME" psql -h 127.0.0.1 -U postgres -d postgres -X -q "$@"; }

docker run -d --name "$NAME" -e POSTGRES_PASSWORD=pw "$IMAGE" >/dev/null || { echo "컨테이너 생성 실패"; exit 2; }
CREATED=1
for i in $(seq 1 90); do psqlc -c 'select 1' >/dev/null 2>&1 && break; sleep 1; done
psqlc -c 'select 1' >/dev/null 2>&1 || { echo "DB 가 안 뜸"; exit 2; }

fail=0; n=0
for f in supabase/migrations/*.sql; do
  b=$(basename "$f"); n=$((n+1))
  if out=$(psqlc -v ON_ERROR_STOP=1 -f - < "$f" 2>&1); then echo "OK   $b"; else echo "FAIL $b"; echo "$out" | grep -i "error" | head -3; fail=1; fi
done
echo "--- 같은 파일 다시 적용(멱등) ---"
for b in 0102b_zones_v2_geom_adj.sql 0103_weather_multiplier_09.sql; do
  psqlc -v ON_ERROR_STOP=1 -f - < "supabase/migrations/$b" >/dev/null 2>&1 && echo "OK   again $b" || { echo "FAIL again $b"; fail=1; }
done
for f in supabase/migrations/0105_*.sql supabase/migrations/0108_*.sql; do
  [ -e "$f" ] || continue
  psqlc -v ON_ERROR_STOP=1 -f - < "$f" >/dev/null 2>&1 && echo "OK   again $(basename "$f")" || { echo "FAIL again $(basename "$f")"; fail=1; }
done
[ "$(psqlc -At -c "select count(*) from cron.job where jobname = 'dalbit-cron-purge' and active")" = 1 ] && echo "OK   예약 dalbit-cron-purge(실행 기록 정리)" || { echo "FAIL: dalbit-cron-purge 예약 없음(0108)"; fail=1; }
echo "--- post_apply_check ---"
psqlc -v ON_ERROR_STOP=1 -f - < supabase/tests/post_apply_check.sql > "$POSTAPPLY" 2>&1 || { echo "FAIL post_apply_check"; fail=1; }
grep -E "^ *(areas|zones|stores|cron_jobs|tables_without_rls|anon_auth_policies) " "$POSTAPPLY"
echo "--- 값 확인 ---"
p=$(psqlc -At -c "select value#>>'{weather,precip}' from app.settings where key='signal'")
echo "settings.signal.weather.precip = $p"; [ "$p" = "0.9" ] || { echo "FAIL: 0.9 가 아님(문서·코드 기본값은 ×0.9)"; fail=1; }
[ "$(psqlc -At -c "select count(*) from pg_tables where schemaname='app'")" -gt 0 ] || fail=1
if [ "$fail" = 0 ]; then echo "PASS: 빈 DB 에 $n 개 마이그레이션 번호순 적용 성공"; else echo "FAIL"; fi
exit "$fail"
