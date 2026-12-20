-- 0106_ai_budget_count_calls — AI 하루 호출 수 한도에서 '실제로 부르지 않은 행'을 뺀다(감사 M2·L09).
-- 배경: app.ai_budget_ok 는 오늘의 prod ai_calls 행을 전부 세어 prod_daily_max_calls(2000)와 비교했다. 그런데 이 표에는
--   캐시 적중(cache_hit)과 예산·차단기 거절(error_code = 'budget'|'breaker') 행도 들어간다. provider 를 부르지 않았고 비용도 0 이다.
--   익명 접수가 많으면 이런 행만으로도 한도에 닿아 전 구역 AI 분류·초안이 멈췄다(거짓 소진).
-- 동작: 호출 수는 provider 를 부른 행만 센다(검증 실패 'validator'·'schema'·시간 초과 등은 부른 호출이라 그대로 센다).
--   비용 합계(하루·누적·dev)와 한도 값, 잠금(pg_advisory_xact_lock)은 그대로다. 파이썬 쪽 app/domain/ai/budget.py 의 집계 조건과 같다.
-- 멱등: create or replace. 여러 번 돌려도 같은 결과. 운영 적용: 사용자 승인 후 tools/psql_supabase.sh session -v ON_ERROR_STOP=1 -1 -f 이 파일.
-- 되돌리기: supabase/rollback/0106_ai_budget_count_calls_down.sql (0003 판 함수로 복귀).
create or replace function app.ai_budget_ok(p_env text, p_est_usd numeric)
returns boolean language plpgsql set search_path = app, pg_temp as $$
declare
  b     jsonb := app.setting('ai_budget');
  spent numeric;
  day0  timestamptz := date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul';
begin
  perform pg_advisory_xact_lock(hashtext('dalbit_ai_budget'));
  if p_env = 'prod' then
    select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env = 'prod' and created_at >= day0;
    if spent + p_est_usd > (b->>'prod_daily_cap_usd')::numeric then return false; end if;
    if (select count(*) from app.ai_calls
         where env = 'prod' and created_at >= day0
           and not cache_hit and coalesce(error_code, '') not in ('budget', 'breaker'))
       >= coalesce((b->>'prod_daily_max_calls')::int, 2000) then return false; end if;
    select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env = 'prod';
    return spent + p_est_usd <= (b->>'prod_total_cap_usd')::numeric;
  end if;
  select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env <> 'prod';
  return spent + p_est_usd <= (b->>'dev_total_cap_usd')::numeric;
end $$;
