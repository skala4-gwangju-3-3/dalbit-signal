-- 0092_more_areas 되돌리기(필요할 때만 손으로). supabase/migrations 밖에 둔다(자동 적용 금지).
-- 사용: tools/psql_supabase.sh session -v ON_ERROR_STOP=1 -1 -f supabase/rollback/0092_more_areas_down.sql
--
-- 1단계(부드럽게, 기본): 새 세 상권을 화면·접수에서 빼기만 한다. 행은 지우지 않는다.
--   * 옛 API 코드(상권 2곳 고정)는 0092 뒤에도 그대로 동작함을 운영 주소에서 확인했다(BE_P8_DONE.md 8절).
--     그래서 이 단계는 '새 코드 배포 뒤 새 상권에서 문제가 났을 때' 쓴다.
update app.zones set accepting = false where area_id in ('sadang', 'garosu', 'changdong');
update app.profiles
   set area_ids = '{seongsu-cafe,kondae}'
 where role in ('ops', 'duty', 'gu') and area_ids = '{seongsu-cafe,kondae,sadang,garosu,changdong}'::text[];
alter table app.profiles alter column area_ids set default '{seongsu-cafe,kondae}';
-- 새 API 코드에서 목록 자체를 빼려면 api/app/core/areas.py 의 AREA_IDS 를 두 곳으로 되돌려 다시 배포한다.

-- 2단계(완전 삭제, 정말 필요할 때만 주석을 풀어 실행). 시험이 만든 보관 신고(is_test)만 있을 때만 안전하다.
-- do $$ begin
--   if exists (select 1 from app.reports where area_id in ('sadang','garosu','changdong') and not is_test) then
--     raise exception '새 상권에 실제 신고가 있다 — 지우지 않는다';
--   end if;
-- end $$;
-- delete from app.notifications where report_id in (select id from app.reports where area_id in ('sadang','garosu','changdong'))
--    or target_store_id in (select s.id from app.stores s join app.zones z on z.id = s.zone_id where z.area_id in ('sadang','garosu','changdong'));
-- delete from app.replies where report_id in (select id from app.reports where area_id in ('sadang','garosu','changdong'));
-- delete from app.report_events where report_id in (select id from app.reports where area_id in ('sadang','garosu','changdong'));
-- delete from app.sandbox_sessions where report_id in (select id from app.reports where area_id in ('sadang','garosu','changdong'));
-- update app.reports set group_id = null where group_id in (select id from app.reports where area_id in ('sadang','garosu','changdong'));
-- delete from app.reports where area_id in ('sadang','garosu','changdong');
-- delete from app.actions where zone_id in (select id from app.zones where area_id in ('sadang','garosu','changdong'));
-- delete from app.signals where area_id in ('sadang','garosu','changdong');
-- delete from app.stores where zone_id in (select id from app.zones where area_id in ('sadang','garosu','changdong'));
-- delete from app.zones where area_id in ('sadang','garosu','changdong');
-- delete from app.city_snapshots where area_id in ('sadang','garosu','changdong');
-- delete from app.collector_state where area_id in ('sadang','garosu','changdong');
-- delete from app.duty_roster where area_id in ('sadang','garosu','changdong');
-- delete from app.area_coefficients where area_id in ('sadang','garosu','changdong');
-- delete from app.areas where id in ('sadang','garosu','changdong');
-- (센서·인허가 행은 다른 상권 계산에 영향이 없어 남겨 둔다. 제약 0092 1절은 넓힌 채로 둬도 기존 행과 충돌하지 않는다.)
