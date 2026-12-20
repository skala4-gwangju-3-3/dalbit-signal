-- 0104_push_roster_is_test — 시연 초기화가 실제 민원을 건드리지 않게 하고, 푸시 제외를 서버 표식(is_test)으로만 판단한다 (2026-12-20)
-- 원칙: 더하기만 한다(열 하나·트리거 하나, 함수 or replace). 멱등. 되돌리기: supabase/rollback/0104_push_roster_is_test_down.sql
--   * QB-06/S-05: reports.demo_submit — '시연 모드(settings.demo.enabled)가 켜진 동안 들어온 신고'를 서버가 접수 시점에 표시한다.
--     POST /api/v1/demo/reset 은 이 표가 켜진 신고(+시연 신고·시험 신고·체험 신고)만 보관한다. 시연이 꺼져 있을 때 들어온 신고는 건드리지 않는다.
--     공개 접수 요청은 이 열을 정할 수 없다(트리거가 덮어쓴다).
--   * QB-03/AI-3: push_recipients 가 글 머리말('[QA시험]')이 아니라 reports.is_test 로 시험 신고를 가른다. 글 머리말만 단 시민 신고도 정상으로 푸시한다.
--   * 적용 순서: 이 파일을 먼저 적용한 뒤 API 를 배포한다(새 API 가 demo_submit 열을 읽는다).

alter table app.reports add column if not exists demo_submit boolean not null default false;
comment on column app.reports.demo_submit is '접수 시점에 시연 모드가 켜져 있었는가(트리거가 정한다). 시연 초기화는 이 표가 켜진 신고만 보관한다';

create or replace function app.reports_mark_demo_submit() returns trigger
language plpgsql set search_path = app, pg_temp as $$
begin
  new.demo_submit := coalesce((app.setting('demo')->>'enabled')::boolean, false)
                     and not (new.is_synthetic or new.is_sandbox or new.is_test);
  return new;
end $$;

drop trigger if exists reports_demo_submit_bi on app.reports;
create trigger reports_demo_submit_bi before insert on app.reports
  for each row execute function app.reports_mark_demo_submit();

-- 푸시 받는 사람: 0093 과 같고, 시험 신고 판단만 is_test 로 바꿨다 ------------------------------------------------
create or replace function app.push_recipients(p_id bigint, p_now timestamptz default now())
returns table (user_id uuid, role text)
language plpgsql stable set search_path = app, pg_temp as $$
declare
  nt     app.notifications;
  rp     app.reports;
  v_area text;
  sh     app.duty_roster;
  used   boolean;
begin
  select * into nt from app.notifications x where x.id = p_id;
  if not found or nt.voided_at is not null then return; end if;
  if nt.report_id is not null then
    select * into rp from app.reports x where x.id = nt.report_id;
    if not found or rp.archived_at is not null or rp.is_sandbox or rp.is_synthetic or rp.status = 'hidden' then return; end if;
    -- 시험 신고(is_test)는 실제 기기를 울리지 않는다. 글 머리말([QA시험])로는 판단하지 않는다(시민이 공개 접수로 흉내 낼 수 있다)
    if rp.is_test then return; end if;
    v_area := rp.area_id;
  else
    v_area := nt.area_id;
  end if;

  if nt.target_store_id is not null then
    return query select p.user_id, 'merchant'::text from app.profiles p
                  where p.store_id = nt.target_store_id and p.active and p.role = 'merchant';
  end if;
  if nt.target_user_id is not null then
    return query select p.user_id, p.role::text from app.profiles p where p.user_id = nt.target_user_id and p.active;
  end if;
  if v_area is null then return; end if;

  if nt.target_role = 'duty' then
    used := app.roster_used(v_area, p_now);
    if used then
      select * into sh from app.duty_roster d
       where d.area_id = v_area and d.starts_at <= p_now and d.ends_at > p_now
       order by d.starts_at desc limit 1;
    end if;
    if used and sh.id is not null then
      return query select p.user_id, 'duty'::text from app.profiles p
                    where p.active and p.role = 'duty'
                      and (p.user_id = sh.user_id
                           or (nt.kind in ('ack_overdue','action_overdue','reply_due_1h') and p.user_id = sh.backup_user_id));
    else
      return query select p.user_id, 'duty'::text from app.profiles p
                    where p.active and p.role = 'duty' and v_area = any(p.area_ids);
      if used then  -- 근무 칸을 쓰는데 지금 빈 시간: 운영도 함께
        return query select p.user_id, 'ops'::text from app.profiles p
                      where p.active and p.role = 'ops' and v_area = any(p.area_ids);
      end if;
    end if;
  elsif nt.target_role = 'ops' then
    if nt.kind in ('ack_overdue','action_overdue','escalated','duty_gap') or (nt.kind = 'new_report' and rp.urgency = 'urgent') then
      return query select p.user_id, 'ops'::text from app.profiles p
                    where p.active and p.role = 'ops' and v_area = any(p.area_ids);
    end if;
  elsif nt.target_role = 'gu' then
    if nt.kind = 'escalated' then
      return query select p.user_id, 'gu'::text from app.profiles p
                    where p.active and p.role = 'gu' and v_area = any(p.area_ids);
    end if;
  end if;
end $$;
grant execute on function app.push_recipients(bigint, timestamptz) to dalbit_api;
