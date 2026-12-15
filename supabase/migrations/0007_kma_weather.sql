-- 0007_kma_weather — 기상청 단기예보를 DB에 남긴다(P4). contracts/schema.sql 에도 같은 내용이 있다(멱등, 여러 번 돌려도 안전).
-- 되돌리기: drop table app.weather_forecasts cascade; (뷰는 0003 의 원래 정의로 다시 만들고, data_sources.kma.kind 는 'api_on_demand' 로)

create table if not exists app.weather_forecasts (
  id         bigint generated always as identity primary key,
  fetched_at timestamptz not null default now(),
  base_time  timestamptz not null,                 -- 기상청 발표 시각(02·05·08·11·14·17·20·23시 KST)
  nx         integer not null,
  ny         integer not null,
  rows       jsonb not null default '[]',          -- [{"dt":"2026-12-16T21:00+09:00","temp":3.0,"pop":20,"pty":0,"sky":1}] 시각별
  source     text not null default 'server' check (source in ('server','replay')),
  unique (nx, ny, base_time)
);
create index if not exists weather_forecasts_recent on app.weather_forecasts (base_time desc, fetched_at desc);
comment on table app.weather_forecasts is '기상청 단기예보(getVilageFcst) 뽑은 값. 신호 계산이 서울시 실시간 날씨가 없거나 오래됐을 때 대체로 쓴다(S4)';

-- 실시간 자료 수집 기간(/about/data): 도시데이터 스냅샷 + 기상청 예보
create or replace view app.v_data_coverage with (security_invoker = true) as
select kind as source_id, min(fetched_at) as period_from, max(fetched_at) as period_to, count(*) as rows
  from app.city_snapshots group by kind
union all
select 'kma'::text, min(fetched_at), max(fetched_at), count(*)
  from app.weather_forecasts having count(*) > 0;

-- RLS·권한(0004 와 같은 방식). 추가·읽기만: UPDATE·DELETE 권한 없음. anon·authenticated 권한 없음.
alter table app.weather_forecasts enable row level security;
revoke all on app.weather_forecasts from public;
revoke all on app.weather_forecasts from anon, authenticated;
drop policy if exists api_weather_forecasts on app.weather_forecasts;
create policy api_weather_forecasts on app.weather_forecasts for all to dalbit_api using (true) with check (true);
revoke all on app.weather_forecasts from dalbit_api;
grant select, insert on app.weather_forecasts to dalbit_api;
grant usage, select on all sequences in schema app to dalbit_api;
grant select on app.v_data_coverage to dalbit_api;

-- 출처 표: 기상청은 이제 3시간마다 모아 저장한다
update app.data_sources set kind = 'realtime_collected' where id = 'kma' and kind <> 'realtime_collected';
