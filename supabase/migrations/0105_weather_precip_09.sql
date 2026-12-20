-- 0105_weather_precip_09 — 새 DB 의 날씨 계수를 코드·문서와 맞춘다(비·눈·강수확률 60%↑ → ×0.9).
-- 배경: 2026-12-19 팀 결정으로 비·눈 계수를 0.3 에서 0.9 로 바꿨다(docs/신호_계산식.md '날씨 계수', rule_v1.py 기본값 0.9, 0103 이 signals 제약에 0.9 허용).
--   그런데 0090_seed.sql 은 계약 원본(contracts/schema.sql §10)의 복사본이라 고치지 않았고, 그 settings.signal.weather.precip 은 0.3 으로 남았다.
--   DB 값이 코드 기본값을 덮어쓰므로(병합 결과 0.3) 빈 DB 에서는 문서와 다르게 계산됐다.
-- 동작: 값이 정확히 0.3 일 때만 0.9 로 바꾼다. 운영자가 이미 다른 값으로 바꿨다면 그대로 둔다. 두 번 돌려도 같은 결과(멱등).
-- 안 건드리는 것: below5·below10 키(코드는 읽지 않는다. 기록용으로 남김), rain_chance_min.
-- 운영 적용: 사용자 승인 후 tools/psql_supabase.sh session -v ON_ERROR_STOP=1 -1 -f 이 파일. API 재배포 필요 없음(설정값을 읽는다). 운영 값이 이미 0.9 면 아무 일도 없다.
-- 되돌리기: update app.settings set value = jsonb_set(value, '{weather,precip}', '0.3'::jsonb) where key = 'signal';
update app.settings
   set value = jsonb_set(value, '{weather,precip}', '0.9'::jsonb, false)
 where key = 'signal'
   and (value #>> '{weather,precip}')::numeric = 0.3;
