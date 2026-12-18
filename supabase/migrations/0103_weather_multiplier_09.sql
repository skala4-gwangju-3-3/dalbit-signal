-- 날씨 계수 규칙 변경(비·눈 ×0.9, 기온 반영 없음): app.signals.weather_multiplier에 0.9를 허용한다.
-- 예전 행(0.3·0.5·0.8)은 기록이므로 값 목록에 그대로 둔다. 운영에는 리드가 따로 적용한다(여기서는 적용하지 않는다).
do $$
declare c text;
begin
  select conname into c from pg_constraint
   where conrelid = 'app.signals'::regclass and contype = 'c'
     and pg_get_constraintdef(oid) like '%weather_multiplier%';
  if c is not null then
    execute format('alter table app.signals drop constraint %I', c);
  end if;
  alter table app.signals add constraint signals_weather_multiplier_check
    check (weather_multiplier in (0.3, 0.5, 0.8, 0.9, 1.0));
end $$;
