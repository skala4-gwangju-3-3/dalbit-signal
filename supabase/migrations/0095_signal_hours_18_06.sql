-- 이슈 #6: 오늘 밤 신호를 서울시 야간경제 시간(18~06시) 12칸으로 넓힌다.
-- app.settings 'signal' 행에서 hours 한 키만 바꾼다(가중치·임계값·late_boost 등 다른 값은 그대로).
-- 운영 적용 순서: 이 마이그레이션 → API 배포. (되돌리기: rollback/0095_signal_hours_18_06_down.sql)
update app.settings
   set value = jsonb_set(value, '{hours}', '[18,19,20,21,22,23,0,1,2,3,4,5]'::jsonb, true)
 where key = 'signal';
