-- 0093_push_roster 되돌리기(필요할 때만 손으로). supabase/migrations 밖에 둔다(자동 적용 금지).
-- 사용: tools/psql_supabase.sh session -v ON_ERROR_STOP=1 -1 -f supabase/rollback/0093_push_roster_down.sql
--
-- 1단계(부드럽게, 기본): 푸시와 당번 교대 예약만 멈춘다. 표·열은 그대로 둔다(옛 API·새 API 둘 다 동작).
update app.settings set value = jsonb_set(value, '{enabled}', 'false') where key = 'push';
do $$
begin
  if exists (select 1 from pg_extension where extname = 'pg_cron') then
    perform cron.unschedule(jobid) from cron.job where jobname in ('dalbit-push', 'dalbit-roster');
  end if;
end $$;

-- sla_tick·demo_age 를 0003 의 원래 몸통으로(열람 지남 → 당번만, 조치 지남 → 운영만, 자동 인계 → 자치구만, +24시간은 sla_tick 결과만).
create or replace function app.sla_tick(p_report_id uuid default null, p_now timestamptz default now())
returns integer language plpgsql set search_path = app, pg_temp as $$
declare
  r   record;
  n   integer := 0;
  eff timestamptz;
begin
  for r in
    select * from app.reports
     where archived_at is null and not is_sandbox
       and status in ('received','assigned','acked','resolved')
       and (p_report_id is null or id = p_report_id)
     for update skip locked
  loop
    eff := p_now + make_interval(mins => r.demo_shift_min);
    if r.acked_at is null and eff > r.ack_due_at then
      n := n + app.notify(r.id, 'ack_overdue', 'duty');
    end if;
    if r.resolved_at is null and eff > r.action_due_at then
      n := n + app.notify(r.id, 'action_overdue', 'ops');
    end if;
    if r.replied_at is null and eff > r.reply_due_at - interval '4 hours' then
      n := n + app.notify(r.id, 'reply_due_4h', 'duty');
    end if;
    if r.replied_at is null and eff > r.reply_due_at - interval '1 hour' then
      n := n + app.notify(r.id, 'reply_due_1h', 'duty');
    end if;
    if r.replied_at is null and eff > r.reply_due_at then
      update app.reports set status = 'escalated', escalated_at = p_now, updated_at = p_now, version = version + 1
       where id = r.id;
      insert into app.report_events (report_id, type, actor_role, detail)
      values (r.id, 'auto_escalated', 'system', jsonb_build_object('demo_shift_min', r.demo_shift_min));
      n := n + 1 + app.notify(r.id, 'escalated', 'gu');
    end if;
  end loop;
  return n;
end $$;

create or replace function app.demo_age(p_report uuid, p_minutes integer, p_actor uuid default null)
returns app.reports language plpgsql set search_path = app, pg_temp as $$
declare r app.reports;
begin
  if not coalesce((app.setting('demo')->>'enabled')::boolean, false) then
    raise exception 'demo_disabled' using errcode = 'P0002';
  end if;
  select * into r from app.reports where id = p_report for update;
  if not found then raise exception 'not_found' using errcode = 'P0002'; end if;
  if not r.is_demo_case then raise exception 'not_demo_case' using errcode = 'P0001'; end if;
  if p_minutes not in (0, 1200, 1441) then raise exception 'bad_minutes' using errcode = '22023'; end if;
  if p_minutes = 0 then
    update app.notifications set voided_at = now()
     where report_id = p_report and voided_at is null
       and kind in ('ack_overdue','action_overdue','reply_due_4h','reply_due_1h','escalated');
    update app.reports
       set demo_shift_min = 0,
           status = case when status = 'escalated' then 'assigned'::app.report_status else status end,
           escalated_at = null, updated_at = now(), version = version + 1
     where id = p_report;
    insert into app.report_events (report_id, type, actor_role, actor_id, detail)
    values (p_report, 'demo_reverted', 'ops', p_actor, '{}');
  else
    update app.reports set demo_shift_min = p_minutes, updated_at = now(), version = version + 1 where id = p_report;
    insert into app.report_events (report_id, type, actor_role, actor_id, detail)
    values (p_report, 'demo_aged', 'ops', p_actor, jsonb_build_object('minutes', p_minutes));
    perform app.sla_tick(p_report);
  end if;
  select * into r from app.reports where id = p_report;
  return r;
end $$;

-- 2단계(완전 삭제, 정말 필요할 때만 주석을 풀어 실행). 새 API 코드를 먼저 옛 코드로 되돌려 배포한 뒤에만.
-- 새 kind 행(shift_start·handover·duty_gap)이 있으면 kind 제약을 되돌리기 전에 지운다.
-- delete from app.notifications where kind in ('shift_start','handover','duty_gap');
-- alter table app.notifications drop constraint if exists notifications_kind_check;
-- alter table app.notifications add constraint notifications_kind_check check (kind in ('new_report','ack_overdue','action_overdue',
--   'reply_due_4h','reply_due_1h','escalated','zone_alert','review_needed'));
-- drop index if exists app.notifications_dedupe_key;
-- drop index if exists app.notifications_push_pending;
-- alter table app.notifications drop constraint if exists notifications_push_state_check;
-- alter table app.notifications drop column if exists area_id, drop column if exists count, drop column if exists starts_at,
--   drop column if exists ends_at, drop column if exists dedupe_key, drop column if exists push_state, drop column if exists pushed_at;
-- drop function if exists app.push_pending();
-- drop function if exists app.push_recipients(bigint, timestamptz);
-- drop function if exists app.roster_tick(timestamptz);
-- drop function if exists app.duty_gaps(text, timestamptz, timestamptz);
-- drop function if exists app.roster_used(text, timestamptz);
-- drop table if exists app.resident_pushes;
-- drop table if exists app.push_subscriptions;
-- drop table if exists app.roster_changes;
-- alter table app.duty_roster drop column if exists created_at;
-- delete from app.settings where key in ('push', 'demo_duty');
