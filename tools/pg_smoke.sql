-- schema.sql 동작 시험(로컬 스텁 위). 실패하면 ON_ERROR_STOP 으로 멈춘다.
\set ON_ERROR_STOP 1
\echo '== T1 표·정책 수'
select count(*) as app_tables from pg_tables where schemaname = 'app';
select count(*) as tables_without_rls from pg_class c join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'app' and c.relkind = 'r' and not c.relrowsecurity;
select count(*) as anon_or_auth_policies from pg_policies where schemaname = 'app'
 and (roles && array['anon','authenticated']::name[]);
\echo '== T2 시드'
select (select count(*) from app.areas) areas, (select count(*) from app.zones) zones, (select count(*) from app.stores) stores,
       (select count(*) from app.settings) settings, (select count(*) from app.data_sources) sources;
\echo '== T3 기한: 02:00 접수, 밤 규칙 켜면 열람 09:30 / 끄면 02:30'
update app.settings set value = jsonb_set(value, '{enabled}', 'true') where key = 'night_rule';
select (app.due_times('2026-12-19 02:00+09', 'normal')).ack_due at time zone 'Asia/Seoul' as ack_on;
update app.settings set value = jsonb_set(value, '{enabled}', 'false') where key = 'night_rule';
select (app.due_times('2026-12-19 02:00+09', 'normal')).ack_due at time zone 'Asia/Seoul' as ack_off,
       (app.due_times('2026-12-19 02:00+09', 'urgent')).action_due at time zone 'Asia/Seoul' as action_urgent,
       (app.due_times('2026-12-19 02:00+09', 'low')).reply_due at time zone 'Asia/Seoul' as reply_low;
\echo '== T4 dalbit_api 로 신고 2건(보통 1, 시연 1) 넣고 시간 이동'
set role dalbit_api;
insert into app.reports (id, public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency,
                         status, ack_due_at, action_due_at, reply_due_at, is_demo_case)
select 'b0000000-0000-4000-8000-000000000001', 'SS2-K7QM', 'SS-2', 'seongsu-cafe', '가게 앞 고성 30분째', 'noise', 'normal', 'noise', 'normal',
       'assigned', d.ack_due, d.action_due, d.reply_due, false from app.due_times(now(), 'normal') d;
insert into app.reports (id, public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency,
                         status, ack_due_at, action_due_at, reply_due_at, is_demo_case)
select 'b0000000-0000-4000-8000-000000000002', 'SS2-D3M0', 'SS-2', 'seongsu-cafe', '골목 쓰레기', 'trash', 'normal', 'trash', 'normal',
       'assigned', d.ack_due, d.action_due, d.reply_due, true from app.due_times(now(), 'normal') d;
reset role;
select (app.demo_age('b0000000-0000-4000-8000-000000000002', 1200)).id is not null as aged_20h;
select public_code, status, demo_shift_min from app.reports order by public_code;
select kind, count(*) from app.notifications group by kind order by kind;
select (app.demo_age('b0000000-0000-4000-8000-000000000002', 1441)).id is not null as aged_24h;
select public_code, status from app.reports order by public_code;
\echo '== T5 같은 tick 두 번 → 알림 늘지 않음'
select count(*) as n_before from app.notifications;
select app.sla_tick();
select count(*) as n_after from app.notifications;
\echo '== T6 되돌리기 → assigned, 알림 무효'
select (app.demo_age('b0000000-0000-4000-8000-000000000002', 0)).status as reverted_status;
select count(*) filter (where voided_at is null) as live_notifs, count(*) filter (where voided_at is not null) as voided from app.notifications;
\echo '== T7 시연 건이 아닌 신고에 시간 이동 → 오류여야 함'
do $$ begin
  perform app.demo_age('b0000000-0000-4000-8000-000000000001', 1441);
  raise exception 'FAIL: 시연 건이 아닌데 통과';
exception when sqlstate 'P0001' then raise notice 'OK not_demo_case 거부';
end $$;
\echo '== T8 report_events 수정 금지'
do $$ begin
  update app.report_events set detail = '{}' where true;
  raise exception 'FAIL: 수정됨';
exception when sqlstate '42501' then raise notice 'OK 추가만';
end $$;
\echo '== T9 daily_15 신호 덮어쓰기 금지, live 는 허용'
insert into app.signals (area_id, zone_id, target_date, hour, run, level, score, components, weather_multiplier, reason, rule_version, forecast_basis, noise_basis)
values ('seongsu-cafe','SS-1','2026-12-18',21,'daily_15','green',31,'{}',0.5,'시험','v1','forecast','none'),
       ('seongsu-cafe','SS-1','2026-12-18',21,'live','green',31,'{}',0.5,'시험','v1','forecast','none');
update app.signals set score = 33 where run = 'live';
do $$ begin
  update app.signals set score = 99 where run = 'daily_15';
  raise exception 'FAIL: 덮어씀';
exception when sqlstate '42501' then raise notice 'OK 15시 고정';
end $$;
\echo '== T10 상태 전이 안전망: assigned → replied 는 거부'
do $$ begin
  update app.reports set status = 'replied' where id = 'b0000000-0000-4000-8000-000000000001';
  raise exception 'FAIL: 건너뜀 허용';
exception when sqlstate '23514' then raise notice 'OK 전이 거부';
end $$;
\echo '== T11 속도 제한: 한도 3, 4번째 거부'
select (app.rl_hit('dev:x', 600, 3)).allowed from generate_series(1,4);
\echo '== T12 AI 비용: dev 누적 4.99 + 0.02 → 거부(상한 5달러), prod 하루 0.49 + 0.02 → 거부(상한 0.50달러)'
insert into app.ai_calls (purpose, provider, model, env, cost_usd, ok) values ('eval','openai','gpt-6-luna','eval',4.99,true);
select app.ai_budget_ok('dev', 0.005) as under_cap, app.ai_budget_ok('dev', 0.02) as over_cap, app.ai_budget_ok('prod', 0.01) as prod_ok;
do $$ begin
  if not app.ai_budget_ok('dev', 0.005) or app.ai_budget_ok('dev', 0.02) or not app.ai_budget_ok('prod', 0.01) then
    raise exception 'FAIL T12 dev 상한';
  end if;
  insert into app.ai_calls (purpose, provider, model, env, cost_usd, ok) values ('classify','jev','jev-1.14.0','prod',0.49,true);
  if app.ai_budget_ok('prod', 0.02) or not app.ai_budget_ok('prod', 0.005) then
    raise exception 'FAIL T12 prod 하루 상한';
  end if;
  raise notice 'OK T12 비용 상한';
end $$;
\echo '== T13 읽을 때 계산(스케줄러 없이): 시연 건 +1441 이면 effective_status=escalated'
update app.reports set demo_shift_min = 1441 where id = 'b0000000-0000-4000-8000-000000000002';
select r.public_code, v.status, v.effective_status, v.reply_remaining_s < 0 as overdue
  from app.v_report_state v join app.reports r using (id) order by r.public_code;
\echo '== T14 anon 은 app 스키마에 못 닿는다'
set role anon;
do $$ begin
  perform 1 from app.reports;
  raise exception 'FAIL: anon 이 읽음';
exception when insufficient_privilege then raise notice 'OK anon 거부';
end $$;
reset role;
\echo '== T15 원문·토큰 열이 없다'
select column_name from information_schema.columns where table_schema = 'app' and table_name = 'reports'
   and (column_name ilike '%raw%' or column_name ilike '%original%' or column_name ilike '%token%');
\echo '== T16 예약 작업 등록(스텁 cron/net/vault 로 직접 실행)'
insert into vault.secrets_stub values ('dalbit_api_base','https://example.invalid'),('dalbit_internal_secret','x');
select cron.schedule('dalbit-deadlines', '* * * * *',  $c$select app.sla_tick()$c$);
select cron.schedule('dalbit-collect', '*/5 * * * *', $c$select app.call_internal('/api/internal/collect', '{}'::jsonb, 25000)$c$);
select app.call_internal('/api/internal/collect', '{}'::jsonb, 25000) is not null as http_called;
select url, timeout_ms, headers ? 'X-Internal-Secret' as has_secret_header from net.calls;
select app.purge_ephemeral();
\echo '== 끝'
