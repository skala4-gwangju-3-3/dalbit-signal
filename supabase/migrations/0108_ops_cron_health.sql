-- 0108_ops_cron_health — 예약 호출·헬스·푸시·정리 보완 (Fable 분석 갈래 ops: A-01·A-04·A-07·A-08·D-01·D-02·D-03·D-05·D-06·D-11)
-- 원칙: 함수 or replace + 인덱스 + 예약 1건 추가. 표·열 변화 없음. 멱등(두 번 적용해도 같은 결과). 되돌리기: supabase/rollback/0108_ops_cron_health_down.sql
--   * call_internal : Vault 비밀 'dalbit_vercel_bypass' 가 있을 때만 x-vercel-protection-bypass 헤더를 더한다. 없거나 Vault 조회가 실패하면 0005 와 똑같이 동작한다.
--                     비밀값은 이 파일에 없다. 켜는 방법(사용자가 정한다): select vault.create_secret('<우회 비밀>', 'dalbit_vercel_bypass');
--   * cron_status   : 같은 모양, 실행 기록 표를 작업마다가 아니라 한 번만 훑는다(최근 3일). cron_health: 헬스용 — 최근 내부 호출 응답 수·2xx 수, 개인정보 정리 작업 실패 여부.
--   * purge_cron_history + 예약 'dalbit-cron-purge'(하루 1회): 3일 지난 cron.job_run_details 삭제.
--   * push_pending  : 10분 넘게 굳은 sending 행도 '보낼 것'으로 센다(발송 쪽 CLAIM 조건과 같다). 부분 인덱스 2개.
--   * purge_ephemeral: 체험 신고 삭제(purge_sandbox)가 실패해도 기기 해시·한도·기기 정리는 끝난다(실패는 sandbox_deleted = -1). rate_limits 는 25시간 보관(가장 긴 창 86400초).

-- 1. 예약 호출: Vercel 로그인 보호 우회 헤더(비밀이 있을 때만) -------------------------------------
create or replace function app.call_internal(p_path text, p_body jsonb default '{}', p_timeout_ms integer default 25000)
returns bigint language plpgsql security definer set search_path = app, pg_temp as $$
declare base text; secret text; bypass text; hdr jsonb;
begin
  select decrypted_secret into base   from vault.decrypted_secrets where name = 'dalbit_api_base';
  select decrypted_secret into secret from vault.decrypted_secrets where name = 'dalbit_internal_secret';
  if base is null or secret is null then
    raise warning 'vault 비밀 없음: dalbit_api_base / dalbit_internal_secret';
    return null;
  end if;
  begin  -- 선택 비밀: 없거나 조회가 실패해도 호출은 기존과 같게 나간다
    select decrypted_secret into bypass from vault.decrypted_secrets where name = 'dalbit_vercel_bypass';
  exception when others then
    bypass := null;
  end;
  hdr := jsonb_build_object('Content-Type', 'application/json', 'X-Internal-Secret', secret);
  if bypass is not null and bypass <> '' then
    hdr := hdr || jsonb_build_object('x-vercel-protection-bypass', bypass);
  end if;
  return net.http_post(url := base || p_path, body := p_body, headers := hdr, timeout_milliseconds := p_timeout_ms);
end $$;
revoke all on function app.call_internal(text, jsonb, integer) from public, dalbit_api;

-- 2. 헬스·운영 화면용 예약 상태 ----------------------------------------------------------------------
-- 같은 열. 실행 기록 표는 인덱스가 없어, 작업마다 따로 찾지 않고 최근 3일(보관 기간)을 한 번만 훑는다.
create or replace function app.cron_status()
returns table (job text, last_run_at timestamptz, last_status text)
language sql stable security definer set search_path = app, cron, pg_temp as $$
  select j.jobname::text, d.start_time, d.status::text
    from cron.job j
    left join (select distinct on (x.jobid) x.jobid, x.start_time, x.status
                 from cron.job_run_details x
                where x.start_time > now() - interval '3 days'
                order by x.jobid, x.start_time desc) d on d.jobid = j.jobid
   where j.active order by j.jobname
$$;
revoke all on function app.cron_status() from public, anon, authenticated;
grant execute on function app.cron_status() to dalbit_api;

-- 헬스 판정 재료: 최근 p_minutes 분의 내부 호출(pg_net) 응답 수·2xx 수(시간 초과·연결 실패는 2xx 가 아님), 개인정보 정리 작업(dalbit-purge·dalbit-mail-purge)의 마지막 실행이 failed 인가.
create or replace function app.cron_health(p_minutes integer default 15)
returns table (http_total integer, http_ok integer, purge_failed boolean)
language sql stable security definer set search_path = app, cron, net, pg_temp as $$
  select (select count(*)::int from net._http_response r where r.created > now() - make_interval(mins => least(greatest(p_minutes, 1), 1440))),
         (select count(*)::int from net._http_response r where r.created > now() - make_interval(mins => least(greatest(p_minutes, 1), 1440)) and r.status_code between 200 and 299),
         coalesce((select bool_or(l.status = 'failed')
                     from (select distinct on (d.jobid) d.status
                             from cron.job_run_details d join cron.job j on j.jobid = d.jobid
                            where j.jobname in ('dalbit-purge', 'dalbit-mail-purge') and d.start_time > now() - interval '3 days'
                            order by d.jobid, d.start_time desc) l), false)
$$;
revoke all on function app.cron_health(integer) from public, anon, authenticated;
grant execute on function app.cron_health(integer) to dalbit_api;

-- 3. 예약 실행 기록 정리(하루 1회). 지우지 않으면 하루 약 1만 행이 쌓인다.
create or replace function app.purge_cron_history(p_days integer default 3) returns integer
language plpgsql security definer set search_path = app, cron, pg_temp as $$
declare n integer;
begin
  delete from cron.job_run_details where coalesce(end_time, start_time) < now() - make_interval(days => greatest(p_days, 1));
  get diagnostics n = row_count;
  return n;
end $$;
revoke all on function app.purge_cron_history(integer) from public, anon, authenticated, dalbit_api;

do $$
begin
  if not exists (select 1 from pg_extension where extname = 'pg_cron') then
    raise notice 'pg_cron 이 꺼져 있다: 실행 기록 정리 예약을 건너뛴다';
    return;
  end if;
  perform cron.schedule('dalbit-cron-purge', '41 18 * * *', $c$select app.purge_cron_history()$c$);  -- 18:41 UTC = 03:41 KST
end $$;

-- 4. 푸시: 굳은 sending 행도 센다(A-08) -----------------------------------------------------------------
create index if not exists notifications_push_sending on app.notifications (id) where push_state = 'sending';
create index if not exists resident_pushes_push_sending on app.resident_pushes (id) where push_state = 'sending';

create or replace function app.push_pending()
returns boolean language sql stable set search_path = app, pg_temp as $$
  select coalesce((app.setting('push')->>'enabled')::boolean, false)
     and (exists (select 1 from app.notifications
                   where voided_at is null and created_at > now() - interval '30 minutes'
                     and (push_state is null or (push_state = 'sending' and coalesce(pushed_at, created_at) < now() - interval '10 minutes')))
          or exists (select 1 from app.resident_pushes
                      where created_at > now() - interval '30 minutes'
                        and (push_state is null or (push_state = 'sending' and coalesce(pushed_at, created_at) < now() - interval '10 minutes'))))
$$;

-- 5. 개인정보 정리: 체험 신고 삭제가 실패해도 나머지는 끝난다(D-06) · 한도 키 25시간(D-05) ------------------
create or replace function app.purge_ephemeral() returns jsonb
language plpgsql set search_path = app, pg_temp as $$
declare a int; b int; c int; d int;
begin
  update app.reports set device_hash = null where device_hash is not null and created_at < now() - interval '24 hours';
  get diagnostics a = row_count;
  delete from app.rate_limits where window_start < now() - interval '25 hours';  -- 가장 긴 창(devday)이 86400초
  get diagnostics b = row_count;
  begin
    c := app.purge_sandbox(24);
  exception when others then  -- 이 블록의 변경만 되돌리고 앞뒤 정리는 유지. 값 -1 로 표시
    raise warning 'purge_sandbox 실패(%): %', sqlstate, sqlerrm;
    c := -1;
  end;
  delete from app.team_devices where expires_at < now();
  get diagnostics d = row_count;
  return jsonb_build_object('device_hash_cleared', a, 'rate_limits_deleted', b, 'sandbox_deleted', c, 'devices_expired', d);
end $$;
