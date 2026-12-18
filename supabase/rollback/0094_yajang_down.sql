-- 0094_yajang_down — 달빛야장 되돌리기. supabase/migrations 밖에 둔다(자동 적용 금지).
-- 사용(psql):
--   기본(숨김만):  psql -v ON_ERROR_STOP=1 -1 -f supabase/rollback/0094_yajang_down.sql
--   완전 되돌리기: psql -v ON_ERROR_STOP=1 -v full=1 -1 -f supabase/rollback/0094_yajang_down.sql
-- 단계
--   1단계(기본): 스위치 끔(features.yajang=false). 행은 지우지 않는다. API가 60초 안에 다시 읽는다.
--   2~3단계(-v full=1): 새 구역에 신고가 한 건이라도 있으면 멈춘다(report_events 는 지울 수 없다). 신고 0건일 때만
--     새 행 삭제 → 스키마 원복. 한 트랜잭션(-1)이라 멈추면 아무것도 바뀌지 않는다.
--   스위치가 켜진 채 2단계를 하지 않는다: 먼저 1단계를 돌리고 60초 뒤에 full 을 돌린다.

-- 1단계
update app.settings set value = value || '{"yajang":false}'::jsonb, updated_at = now() where key = 'features';

\if :{?full}
set lock_timeout = '3s';

-- 가드: 새 상권에 신고(시험 신고 포함)가 있으면 행 삭제 불가
do $$
begin
  if exists (select 1 from app.reports where area_id like 'yj-%') then
    raise exception '새 상권(yj-)에 신고가 있다 — 행을 지우지 않는다. 1단계(숨김)만 유지한다';
  end if;
end $$;

-- 2단계: 새 행 삭제(할 일 → 신호 → 가게 → 구역 → 계수 → 패턴 → 상권, 계정 범위 원복)
update app.profiles
   set area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong}'
 where area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong,yj-kondae-mat,yj-sadang-orak,yj-sadang1,yj-serosu,yj-changdong-st,yj-sangbong}'::text[];
update app.profiles p set area_ids = (select coalesce(array_agg(x), '{}') from unnest(p.area_ids) x where x not like 'yj-%')
 where exists (select 1 from unnest(p.area_ids) x where x like 'yj-%');   -- 일부만 덧붙은 계정도 정리
delete from app.notifications where area_id like 'yj-%'
   or target_store_id in (select s.id from app.stores s join app.zones z on z.id = s.zone_id where z.area_id like 'yj-%');
delete from app.duty_roster where area_id like 'yj-%';
delete from app.actions where zone_id in (select id from app.zones where area_id like 'yj-%');
delete from app.signals where area_id like 'yj-%';   -- signals 는 dalbit_api 에게 delete 가 막혀 있다: postgres 로 실행한다
delete from app.stores where zone_id in (select id from app.zones where area_id like 'yj-%');
delete from app.zones where area_id like 'yj-%';
delete from app.city_snapshots where area_id like 'yj-%';
delete from app.collector_state where area_id like 'yj-%';
delete from app.area_coefficients where area_id like 'yj-%';
delete from app.area_pop_pattern where area_id like 'yj-%';
delete from app.areas where id like 'yj-%';

-- 3단계: 스키마 원복(2단계 뒤에만)
alter table app.areas drop constraint if exists areas_pop_source_check;
alter table app.areas drop constraint if exists areas_pop_mode_check;
alter table app.areas drop column if exists pop_source_area_id;
alter table app.areas drop column if exists pop_mode;
drop table if exists app.area_pop_pattern;
alter table app.areas alter column poi_code set not null;
alter table app.areas alter column citydata_area_nm set not null;
alter table app.zones drop constraint if exists zones_id_check;
alter table app.zones add constraint zones_id_check check (id ~ '^(SS|KD|SD|GR|CD)-[1-9]$');
alter table app.reports drop constraint if exists reports_public_code_check;
alter table app.reports add constraint reports_public_code_check check (public_code ~ '^(SS|KD|SD|GR|CD)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$');
-- 중랑구 인허가 행이 이미 적재돼 있으면 구 목록은 넓힌 채로 둔다(행을 지우지 않는다).
do $$
begin
  if exists (select 1 from app.permit_restaurants where gu = '중랑구') then
    raise notice '중랑구 인허가 행이 있어 permit_restaurants_gu_check 는 넓힌 채로 둔다';
  else
    alter table app.permit_restaurants drop constraint if exists permit_restaurants_gu_check;
    alter table app.permit_restaurants add constraint permit_restaurants_gu_check
      check (gu in ('성동구','광진구','동작구','관악구','서초구','강남구','도봉구','노원구'));
  end if;
end $$;
update app.settings set value = value - 'yajang', updated_at = now() where key = 'features';
reset lock_timeout;
\endif
