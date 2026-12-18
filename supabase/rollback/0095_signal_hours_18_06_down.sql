-- 0095 되돌리기: 18~02시 9칸.
update app.settings
   set value = jsonb_set(value, '{hours}', '[18,19,20,21,22,23,0,1,2]'::jsonb, true)
 where key = 'signal';
