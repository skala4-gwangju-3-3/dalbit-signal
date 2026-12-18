-- 0099 되돌리기: 옛 표시 이름으로 복원
update app.profiles set display_name = case display_name
    when '운영 담당자' then '상인회 운영'
    when '지자체 담당자' then '자치구 담당'
    when '김하늘' then '김당번'
    when '박서준' then '박당번'
    when '최지우' then '최당번'
  end
 where display_name in ('운영 담당자', '지자체 담당자', '김하늘', '박서준', '최지우');
