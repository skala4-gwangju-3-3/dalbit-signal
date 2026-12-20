#!/usr/bin/env bash
# 빈 DB 전체 적용 시험: supabase/migrations/*.sql 을 번호순으로 그대로(우회 없이) 새 Postgres 에 적용한다.
#   사용: scripts/check_migrations_fresh.sh [컨테이너이름] [--keep]
#   - 로컬 도커 Postgres 컨테이너만 쓴다(포트 공개 없음, docker exec 로 접근). 운영 DB·비밀·네트워크 접속 없음.
#   - 끝나면(성공·실패 모두) 이 스크립트가 만든 컨테이너를 지운다. --keep 이면 남긴다.
#   - 확인: ① 모든 마이그레이션 성공 ② 같은 파일을 한 번 더 적용해도 성공(0102b·0103·0104·0105·0106·0107·0108·0109 멱등, 번호순으로 적용 → 함수 지문도 그대로)
#           ③ supabase/tests/post_apply_check.sql 실행 + 핵심 수치 ④ settings.signal.weather.precip = 0.9
#           ⑤ 롤백: supabase/rollback/*_down.sql 을 번호 내림차순으로 모두 적용 → 짝이 되는 migrations 파일을 번호순으로 다시 적용 → post_apply_check 한 번 더
#              롤백 단계마다 '되돌려졌는지'를 단언한다(함수 정의 지문·객체 존재·예약 유무. 정의 문자열은 보지 않는다 → 갈래가 0108·0109 를 고쳐도 깨지지 않는다):
#                0109 down → purge_ephemeral 이 바뀜, cron_health·예약은 남음 / 0108 down → cron_health·purge_cron_history·예약·인덱스 사라짐, 함수 5개 바뀜(call_internal·cron_status·push_pending·tg_touch, purge_ephemeral 은 0109 롤백 뒤 판과 비교)
#                0107 down → purge_sandbox 사라짐 / 0106 down → ai_budget_ok 바뀜 / 0104 down → demo_submit 열·트리거 사라짐
#                다 마치면 함수 지문과 post_apply_check 핵심 수치가 롤백 전과 같다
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
cleanup() { rm -f "$POSTAPPLY" "${POSTAPPLY0:-}"; [ "$CREATED" = 1 ] && [ "$KEEP" = 0 ] && docker rm -f "$NAME" >/dev/null 2>&1; }
trap cleanup EXIT
POSTAPPLY0="$(mktemp)"
psqlc() { docker exec -i -e PGPASSWORD=pw "$NAME" psql -h 127.0.0.1 -U postgres -d postgres -X -q "$@"; }

docker run -d --name "$NAME" -e POSTGRES_PASSWORD=pw "$IMAGE" >/dev/null || { echo "컨테이너 생성 실패"; exit 2; }
CREATED=1
for i in $(seq 1 90); do psqlc -c 'select 1' >/dev/null 2>&1 && break; sleep 1; done
psqlc -c 'select 1' >/dev/null 2>&1 || { echo "DB 가 안 뜸"; exit 2; }

fail=0; n=0
# --- 롤백 단언 도우미: 정의 문자열 대신 지문(md5)·객체 존재·예약 유무로 본다 ---
FNS="purge_ephemeral() tg_touch() call_internal(text,jsonb,integer) cron_status() push_pending() push_recipients(bigint,timestamptz) ai_budget_ok(text,numeric) tg_forbid_change() purge_sandbox(integer) cron_health(integer) purge_cron_history(integer)"
fp() { psqlc -At -c "select coalesce(md5(pg_get_functiondef(to_regprocedure('app.$1'))), 'absent')"; }
snap() { for f in $FNS; do echo "$f $(fp "$f")"; done; }
base_fp() { echo "$SNAP0" | awk -v k="$1" '$1==k{print $2}'; }
fn_exists() { [ "$(fp "$1")" != absent ]; }
changed() { local a; a="$(fp "$1")"; [ "$a" != "$(base_fp "$1")" ]; }   # 롤백 전 판과 다르다(없어진 것 포함)
job_on() { [ "$(psqlc -At -c "select count(*) from cron.job where jobname = 'dalbit-cron-purge' and active")" = 1 ]; }
rel_exists() { [ "$(psqlc -At -c "select to_regclass('$1') is not null")" = t ]; }
col_exists() { [ "$(psqlc -At -c "select count(*) from information_schema.columns where table_schema='app' and table_name='$1' and column_name='$2'")" = 1 ]; }
trg_exists() { [ "$(psqlc -At -c "select count(*) from pg_trigger where tgname = '$1' and not tgisinternal")" = 1 ]; }
chk() { local d="$1"; shift; if "$@"; then echo "OK   확인 $d"; else echo "FAIL 확인 $d"; fail=1; fi; }
nchk() { local d="$1"; shift; if "$@"; then echo "FAIL 확인 $d"; fail=1; else echo "OK   확인 $d"; fi; }
metrics() { grep -E "^ *(tables_app|tables_without_rls|anon_auth_policies|functions_app|areas|zones|stores|settings|data_sources|cron_jobs) " "$1" | tr -s ' ' | sort; }
after_down() {  # 롤백 파일 하나를 적용한 직후 상태를 확인한다
  case "$1" in
    0109_*) chk "0109 down: purge_ephemeral 이 롤백 전 판과 다르다" changed "purge_ephemeral()"
            PE_AFTER_0109_DOWN="$(fp "purge_ephemeral()")"  # 0108 단계가 '직전 단계(0109 롤백 뒤)와 달라졌는지' 비교하는 기준
            chk "0109 down: cron_health 는 남아 있다(0108 은 그대로)" fn_exists "cron_health(integer)"
            chk "0109 down: 예약 dalbit-cron-purge 는 남아 있다" job_on;;
    0108_*) nchk "0108 down: cron_health 가 사라졌다" fn_exists "cron_health(integer)" && true
            nchk "0108 down: purge_cron_history 가 사라졌다" fn_exists "purge_cron_history(integer)"
            nchk "0108 down: 예약 dalbit-cron-purge 가 사라졌다" job_on
            nchk "0108 down: 인덱스 notifications_push_sending 이 사라졌다" rel_exists "app.notifications_push_sending"
            nchk "0108 down: 인덱스 resident_pushes_push_sending 이 사라졌다" rel_exists "app.resident_pushes_push_sending"
            for f in "call_internal(text,jsonb,integer)" "cron_status()" "push_pending()" "tg_touch()"; do chk "0108 down: $f 가 롤백 전 판과 다르다" changed "$f"; done
            # purge_ephemeral 은 0109 롤백 때 이미 롤백 전 판과 달라져 있다(항상 참). 직전 단계(0109 롤백 뒤) 판과 달라졌는지로 본다
            chk "0108 down: purge_ephemeral 이 직전 단계(0109 롤백 뒤) 판과 다르다" test "$(fp "purge_ephemeral()")" != "${PE_AFTER_0109_DOWN:-}";;
    0107_*) nchk "0107 down: purge_sandbox 가 사라졌다" fn_exists "purge_sandbox(integer)"
            chk "0107 down: tg_forbid_change 가 롤백 전 판과 다르다" changed "tg_forbid_change()";;
    0106_*) chk "0106 down: ai_budget_ok 가 롤백 전 판과 다르다" changed "ai_budget_ok(text,numeric)";;
    0104_*) nchk "0104 down: reports.demo_submit 열이 사라졌다" col_exists reports demo_submit
            nchk "0104 down: 트리거 reports_demo_submit_bi 가 사라졌다" trg_exists reports_demo_submit_bi
            chk "0104 down: push_recipients 가 롤백 전 판과 다르다" changed "push_recipients(bigint,timestamptz)";;
  esac
}
for f in supabase/migrations/*.sql; do
  b=$(basename "$f"); n=$((n+1))
  if out=$(psqlc -v ON_ERROR_STOP=1 -f - < "$f" 2>&1); then echo "OK   $b"; else echo "FAIL $b"; echo "$out" | grep -i "error" | head -3; fail=1; fi
done
echo "--- 같은 파일 다시 적용(멱등) ---"
for b in 0102b_zones_v2_geom_adj.sql 0103_weather_multiplier_09.sql; do
  psqlc -v ON_ERROR_STOP=1 -f - < "supabase/migrations/$b" >/dev/null 2>&1 && echo "OK   again $b" || { echo "FAIL again $b"; fail=1; }
done
SNAP_BEFORE_AGAIN="$(snap)"
# 번호순으로 다시 적용한다(0107 을 0109 뒤에 다시 적용하면 purge_ephemeral 이 0107 판으로 돌아가는 것은 멱등이 아니라 순서 문제다). 0104·0106·0107 은 운영에 이미 적용돼 있으니 재적용 안전을 여기서 본다
for f in supabase/migrations/0104_*.sql supabase/migrations/0105_*.sql supabase/migrations/0106_*.sql supabase/migrations/0107_*.sql supabase/migrations/0108_*.sql supabase/migrations/0109_*.sql; do
  [ -e "$f" ] || continue
  psqlc -v ON_ERROR_STOP=1 -f - < "$f" >/dev/null 2>&1 && echo "OK   again $(basename "$f")" || { echo "FAIL again $(basename "$f")"; fail=1; }
done
[ "$(snap)" = "$SNAP_BEFORE_AGAIN" ] && echo "OK   재적용 뒤 함수 지문이 그대로(멱등)" || { echo "FAIL: 재적용 뒤 함수 지문이 달라졌다"; fail=1; }
SNAP0="$(snap)"  # 롤백 전 기준(번호순 적용 + 재적용 뒤)
psqlc -v ON_ERROR_STOP=1 -f - < supabase/tests/post_apply_check.sql > "$POSTAPPLY0" 2>&1 || { echo "FAIL post_apply_check(롤백 전)"; fail=1; }
[ "$(metrics "$POSTAPPLY0" | wc -l | tr -d ' ')" -ge 8 ] && echo "OK   롤백 전 post_apply_check 수치 $(metrics "$POSTAPPLY0" | wc -l | tr -d ' ')개 확보" || { echo "FAIL: post_apply_check 수치를 읽지 못함"; fail=1; }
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
    after_down "$b"
    if [ -e "supabase/migrations/$base.sql" ]; then ups="$ups supabase/migrations/$base.sql"
    else for u in supabase/migrations/${base%%_*}[a-z]_*.sql; do [ -e "$u" ] && ups="$ups $u"; done; fi
  done
  for u in $(printf '%s\n' $ups | sort -u); do
    out=$(psqlc -v ON_ERROR_STOP=1 -f - < "$u" 2>&1) && echo "OK   re-up $(basename "$u")" || { echo "FAIL re-up $(basename "$u")"; echo "$out" | grep -i error | head -3; fail=1; }
  done
fi
if [ "${ROLLBACK_CHECK:-1}" = 1 ]; then
  [ "$(snap)" = "$SNAP0" ] && echo "OK   롤백 후 재적용: 함수 지문이 롤백 전과 같다" || { echo "FAIL: 롤백 후 재적용 뒤 함수 지문이 롤백 전과 다르다"; diff <(echo "$SNAP0") <(snap) | head -6; fail=1; }
  job_on && echo "OK   롤백 후 재적용: 예약 dalbit-cron-purge 복구" || { echo "FAIL: 롤백 후 재적용 뒤 예약 없음"; fail=1; }
  psqlc -v ON_ERROR_STOP=1 -f - < supabase/tests/post_apply_check.sql > "$POSTAPPLY" 2>&1 || { echo "FAIL post_apply_check(롤백 후)"; fail=1; }
  [ "$(metrics "$POSTAPPLY")" = "$(metrics "$POSTAPPLY0")" ] && echo "OK   롤백 후 재적용: post_apply_check 수치가 롤백 전과 같다" || { echo "FAIL: post_apply_check 수치가 롤백 전과 다르다"; diff <(metrics "$POSTAPPLY0") <(metrics "$POSTAPPLY") | head -6; fail=1; }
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
