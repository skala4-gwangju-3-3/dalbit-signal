#!/usr/bin/env bash
# 빈 DB 전체 적용 시험: supabase/migrations/*.sql 을 번호순으로 그대로(우회 없이) 새 Postgres 에 적용한다.
#   사용: scripts/check_migrations_fresh.sh [컨테이너이름] [--keep]
#   - 로컬 도커 Postgres 컨테이너만 쓴다(포트 공개 없음, docker exec 로 접근). 운영 DB·비밀·네트워크 접속 없음.
#   - 끝나면(성공·실패 모두) 이 스크립트가 만든 컨테이너를 지운다. --keep 이면 남긴다.
#   - 확인: ① 모든 마이그레이션 성공 ② 같은 파일을 한 번 더 적용해도 성공(0102b·0103·0105·0108·0109 멱등)
#           ③ supabase/tests/post_apply_check.sql 실행 + 핵심 수치 ④ settings.signal.weather.precip = 0.9
#           ⑤ 롤백: supabase/rollback/*_down.sql 을 번호 내림차순으로 모두 적용 → 짝이 되는 migrations 파일을 번호순으로 다시 적용 → post_apply_check 한 번 더
#              (파일 목록으로 자동 처리하므로 새 마이그레이션·롤백을 추가하면 이 시험이 알아서 포함한다. 끄려면 ROLLBACK_CHECK=0)
#              짝 규칙: NNNN_이름_down.sql ↔ migrations/NNNN_이름.sql (0094 는 0094a·0094b 둘, 0094 롤백은 -v full=1, 0100 은 off 먼저, alt 짝은 건너뜀. *_off.sql 은 롤백이 아니라 끄기라 따로 안 센다)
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
for f in supabase/migrations/0105_*.sql supabase/migrations/0108_*.sql supabase/migrations/0109_*.sql; do
  [ -e "$f" ] || continue
  psqlc -v ON_ERROR_STOP=1 -f - < "$f" >/dev/null 2>&1 && echo "OK   again $(basename "$f")" || { echo "FAIL again $(basename "$f")"; fail=1; }
done
[ "$(psqlc -At -c "select count(*) from cron.job where jobname = 'dalbit-cron-purge' and active")" = 1 ] && echo "OK   예약 dalbit-cron-purge(실행 기록 정리)" || { echo "FAIL: dalbit-cron-purge 예약 없음(0108)"; fail=1; }
if [ "${ROLLBACK_CHECK:-1}" = 1 ]; then
  echo "--- 롤백 SQL 적용(번호 내림차순) → 다시 적용 ---"
  downs=$(ls supabase/rollback/*_down.sql 2>/dev/null | sort -r)
  ups=""
  for f in $downs; do
    b=$(basename "$f"); base="${b%_down.sql}"
    if [ -e "supabase/migrations/alt/$base.sql" ] && [ ! -e "supabase/migrations/$base.sql" ]; then
      echo "SKIP down $b (짝이 migrations/alt 의 택일 파일이라 표준 적용 대상이 아니다)"; continue
    fi
    extra=()
    case "$base" in
      0094_*) extra=(-v full=1);;  # 기본은 숨기기만, 완전 삭제는 -v full=1
      0100_reply_email)  # 스위치를 먼저 끄고 40초 대기를 건너뛴다(시험이라 updated_at 만 과거로 돌린다)
        psqlc -v ON_ERROR_STOP=1 -f - < supabase/rollback/0100_reply_email_off.sql >/dev/null 2>&1 || { echo "FAIL 0100_reply_email_off.sql"; fail=1; }
        psqlc -c "update app.settings set updated_at = now() - interval '2 minutes' where key = 'features'" >/dev/null 2>&1;;
    esac
    out=$(psqlc -v ON_ERROR_STOP=1 ${extra[@]+"${extra[@]}"} -f - < "$f" 2>&1) && echo "OK   down $b" || { echo "FAIL down $b"; echo "$out" | grep -i error | head -3; fail=1; }
    if [ -e "supabase/migrations/$base.sql" ]; then ups="$ups supabase/migrations/$base.sql"
    else for u in supabase/migrations/${base%%_*}[a-z]_*.sql; do [ -e "$u" ] && ups="$ups $u"; done; fi
  done
  for u in $(printf '%s\n' $ups | sort -u); do
    out=$(psqlc -v ON_ERROR_STOP=1 -f - < "$u" 2>&1) && echo "OK   re-up $(basename "$u")" || { echo "FAIL re-up $(basename "$u")"; echo "$out" | grep -i error | head -3; fail=1; }
  done
fi
# 0108(ops)·0109(core)가 같은 함수를 정의했다: 마지막 판(0109)이 두 쪽의 변경을 모두 가져야 한다(롤백 뒤 재적용 포함)
[ "$(psqlc -At -c "select (d like '%idem_cleared%' and d like '%25 hours%' and d like '%exception when others%') from (select pg_get_functiondef('app.purge_ephemeral()'::regprocedure) d) x")" = t ] && echo "OK   purge_ephemeral 이 0108·0109 변경을 모두 가짐" || { echo "FAIL: purge_ephemeral 이 0108·0109 변경을 모두 갖지 않음"; fail=1; }
echo "--- post_apply_check ---"
psqlc -v ON_ERROR_STOP=1 -f - < supabase/tests/post_apply_check.sql > "$POSTAPPLY" 2>&1 || { echo "FAIL post_apply_check"; fail=1; }
grep -E "^ *(areas|zones|stores|cron_jobs|tables_without_rls|anon_auth_policies) " "$POSTAPPLY"
echo "--- 값 확인 ---"
p=$(psqlc -At -c "select value#>>'{weather,precip}' from app.settings where key='signal'")
echo "settings.signal.weather.precip = $p"; [ "$p" = "0.9" ] || { echo "FAIL: 0.9 가 아님(문서·코드 기본값은 ×0.9)"; fail=1; }
[ "$(psqlc -At -c "select count(*) from pg_tables where schemaname='app'")" -gt 0 ] || fail=1
if [ "$fail" = 0 ]; then echo "PASS: 빈 DB 에 $n 개 마이그레이션 번호순 적용 성공(ROLLBACK_CHECK 가 꺼져 있지 않으면 롤백·재적용 포함)"; else echo "FAIL"; fi
exit "$fail"
