"""schema.sql 을 실제 Supabase 에 '임시 스키마 + ROLLBACK' 으로 올려 본다.

- app 스키마 → p1_check, 역할 dalbit_api → p1chk_api 로 이름만 바꾼 사본을 만든다.
- 한 트랜잭션 안에서: 스키마 적용 → pg_smoke.sql(T1~T15) → 실제 pg_cron/pg_net 등록 확인 → ROLLBACK.
- 끝나면 p1_check 스키마·p1chk_api 역할·cron 작업이 남지 않았는지 따로 확인한다.
- PostGIS 는 extensions 스키마에 미리 켜 둔다. pg_cron·pg_net 은 트랜잭션 안에서만 켜고 되돌린다.

사용: .venv/bin/python tools/schema_dryrun.py <schema.sql> <pg_smoke.sql>
"""
import atexit
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
schema_src, smoke_src = map(pathlib.Path, sys.argv[1:3])
tmp = pathlib.Path(tempfile.mkdtemp(prefix="p1_schema_dryrun_"))  # 새 0700 폴더(고정 경로를 미리 만들어 두는 일을 막는다). 끝에 지운다
atexit.register(shutil.rmtree, tmp, ignore_errors=True)


def rename(text: str) -> str:
    text = re.sub(r"(?<!-)\bapp\b", "p1_check", text)
    return re.sub(r"\bdalbit_api\b", "p1chk_api", text)


schema = rename(schema_src.read_text(encoding="utf-8"))
smoke = rename(smoke_src.read_text(encoding="utf-8"))
smoke = smoke.split("\\echo '== T16")[0]  # T16 은 스텁(vault.secrets_stub, net.calls) 전용 → 아래 실제 확인으로 대신
(tmp / "schema.sql").write_text(schema, encoding="utf-8")
(tmp / "smoke.sql").write_text(smoke, encoding="utf-8")

runner = f"""\\set ON_ERROR_STOP 1
\\timing off
begin;
create extension if not exists pg_cron;
create extension if not exists pg_net with schema extensions;
create schema p1_check;
set local search_path = p1_check, public, extensions;
\\echo '== 스키마 적용'
\\i {tmp / 'schema.sql'}

\\echo '== 실제 PostGIS 함수(스텁이 아닌 값)'
select extensions.postgis_lib_version() as postgis,
       round(extensions.st_distance(extensions.st_makepoint(127.0531,37.5448)::extensions.geography,
                                    extensions.st_makepoint(127.0697,37.5440)::extensions.geography)) as sensor_gap_m,
       (select count(*) from extensions.spatial_ref_sys where srid in (4326,5174,5181,5186)) as srids;
select a.id, extensions.st_npoints(a.geom) as pts, extensions.st_isvalid(a.geom) as valid,
       round(extensions.st_area(a.geom::extensions.geography)) as area_m2 from p1_check.areas a order by 1;
select count(*) as zones, count(*) filter (where z.geom is not null) as zones_with_geom from p1_check.zones z;
\\echo '== pg_smoke T1~T15'
\\i {tmp / 'smoke.sql'}
\\echo '== T16 실제 pg_cron 등록(트랜잭션 안)'
select jobname, schedule from cron.job where jobname like 'dalbit-%' order by 1;
select p1_check.call_internal('/api/internal/collect', '{{}}'::jsonb, 25000) is null as no_vault_secret_returns_null;
rollback;
\\echo '== ROLLBACK 끝'
"""
(tmp / "run.sql").write_text(runner, encoding="utf-8")
psql = [str(HERE / "psql_supabase.sh"), "session", "-X", "-q", "-P", "pager=off"]
r = subprocess.run(psql + ["-f", str(tmp / "run.sql")], capture_output=True, text=True)
print(r.stdout[-12000:])
print(r.stderr[-4000:], file=sys.stderr)
after = subprocess.run(psql + ["-A", "-t", "-c",
    "select 'schema_left='||count(*) from pg_namespace where nspname='p1_check' "
    "union all select 'role_left='||count(*) from pg_roles where rolname='p1chk_api' "
    "union all select 'pg_cron_installed='||count(*) from pg_extension where extname='pg_cron' "
    "union all select 'pg_net_installed='||count(*) from pg_extension where extname='pg_net' "
    "union all select 'postgis_installed='||count(*) from pg_extension where extname='postgis'"],
    capture_output=True, text=True)
print("== 정리 확인\n" + after.stdout + after.stderr)
left = "schema_left=0" in after.stdout and "role_left=0" in after.stdout
sys.exit(0 if (r.returncode == 0 and left) else 1)
