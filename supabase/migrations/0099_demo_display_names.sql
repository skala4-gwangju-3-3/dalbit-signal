-- 0099_demo_display_names — 시연 계정 표시 이름을 새 용어로 (2026-12-19)
-- app.profiles.display_name 만 바꾼다. 여러 번 돌려도 같은 결과다.
update app.profiles set display_name = case display_name
    when '상인회 운영' then '운영 담당자'
    when '자치구 담당' then '지자체 담당자'
    when '김당번' then '김하늘'
    when '박당번' then '박서준'
    when '최당번' then '최지우'
  end
 where display_name in ('상인회 운영', '자치구 담당', '김당번', '박당번', '최당번');
