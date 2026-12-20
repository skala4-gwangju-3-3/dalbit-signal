-- 0106 되돌리기: app.ai_budget_ok 를 0003 판(캐시 적중·거절 행도 호출 수에 센다)으로 되돌린다. 파이썬 쪽은 먼저 0106 이전 판으로 되돌려도 된다(둘은 따로 동작한다).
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
    if (select count(*) from app.ai_calls where env = 'prod' and created_at >= day0)
       >= coalesce((b->>'prod_daily_max_calls')::int, 2000) then return false; end if;
    select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env = 'prod';
    return spent + p_est_usd <= (b->>'prod_total_cap_usd')::numeric;
  end if;
  select coalesce(sum(cost_usd), 0) into spent from app.ai_calls where env <> 'prod';
  return spent + p_est_usd <= (b->>'dev_total_cap_usd')::numeric;
end $$;
