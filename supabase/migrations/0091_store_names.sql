-- 0091(시드 뒤): 가게 표시 이름 정리 (12/16)
-- '시연 가게 16'처럼 번호만 있는 가상 상호를 '성수 2구역 가게 A'처럼 구역과 함께 읽히게 바꾼다.
-- 상호는 여전히 가상이다(자료 출처 페이지에 명시). 가게 계정 표시 이름도 맡은 가게 이름과 같게 맞춘다.
with s as (
  select st.id,
         (case when z.name like '성수%' then '성수 ' else '건대 ' end)
           || regexp_replace(z.name, '^.* ', '') || ' 가게 '
           || chr(64 + row_number() over (partition by st.zone_id
                                          order by nullif(regexp_replace(st.display_name, '\D', '', 'g'), '')::int nulls last, st.id)::int) as new_name
  from app.stores st
  join app.zones z on z.id = st.zone_id
  where st.display_name like '시연 가게 %'
)
update app.stores st set display_name = s.new_name from s where st.id = s.id;

update app.profiles p set display_name = st.display_name
from app.stores st
where p.role = 'merchant' and p.store_id = st.id and p.display_name like '시연 가게 %';
