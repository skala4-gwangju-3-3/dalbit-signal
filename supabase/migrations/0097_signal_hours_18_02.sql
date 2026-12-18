-- 이슈 #22: 오늘 밤 신호를 18~02시 9칸으로 줄인다(#6에서 넓힌 18~06시 12칸을 되돌림).
-- app.settings 'signal' 행에서 hours 한 키만 바꾼다(가중치·임계값·late_boost 등 다른 값은 그대로).
-- 밤 경계 06시(0~5시는 전날 밤)와 23시 이후 주거 ×1.2 규칙은 바꾸지 않는다.
-- 운영 적용 순서: 이 마이그레이션 → API·웹 배포. (되돌리기: rollback/0097_signal_hours_18_02_down.sql)
update app.settings
   set value = jsonb_set(value, '{hours}', '[18,19,20,21,22,23,0,1,2]'::jsonb, true)
 where key = 'signal';
