-- 0097 되돌리기: 18~06시 12칸(0095 상태)으로 복구. 되돌린 뒤에는 API·웹도 이전 배포로 되돌린다.
update app.settings
   set value = jsonb_set(value, '{hours}', '[18,19,20,21,22,23,0,1,2,3,4,5]'::jsonb, true)
 where key = 'signal';
