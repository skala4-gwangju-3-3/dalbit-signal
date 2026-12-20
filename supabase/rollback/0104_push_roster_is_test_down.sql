-- 0104 되돌리기: demo_submit 열·트리거를 없애고 push_recipients 를 0093 판으로 되돌린다(글 머리말 '[QA시험]' 판단으로 복귀).
-- 먼저 API 를 0104 이전 판으로 되돌린 뒤 돌린다(새 API 는 demo_submit 열을 읽는다).
drop trigger if exists reports_demo_submit_bi on app.reports;
drop function if exists app.reports_mark_demo_submit();
alter table app.reports drop column if exists demo_submit;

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
    -- 자동 시험(qa/·api/tests)이 만든 신고는 글 앞에 '[QA시험]' 이 붙는다 → 실제 기기를 울리지 않는다
    if rp.text_masked like '[QA시험]%' then return; end if;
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
