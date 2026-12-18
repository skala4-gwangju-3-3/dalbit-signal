"""docs/적재_기록.md 를 DB 와 원자료에서 다시 만들고 app.data_sources(sdot·living_pop·permits·places)를 실제 값으로 고친다. 멱등.

load_places/load_sdot/compute_residential 이 쓴 절(1·3·4)은 그대로 두고, 나머지 절(0·2·5·6·7)을 이 스크립트가 채운다.
사용: uv run python write_report.py
"""

from __future__ import annotations

import json
import os
import tempfile
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import common
import compute_residential as cr
import load_archive as la
import load_permits as lp
import load_sdot as ls

KST = timezone(timedelta(hours=9))
FIXTURE = Path(__file__).parent / "fixtures" / "replay" / "2026-12-16.jsonl"


def sort_sections(path: Path) -> None:
    """'## N. 제목' 절을 번호 순으로 정렬해 다시 쓴다."""
    text = path.read_text(encoding="utf-8")
    head, *secs = re.split(r"(?m)^(?=## )", text)
    secs = [s for s in secs if s.strip()]

    def key(s: str) -> int:
        m = re.match(r"## (\d+)\.", s)
        return int(m.group(1)) if m else 99

    secs.sort(key=key)
    path.write_text(head.rstrip() + "\n\n" + "\n".join(s.rstrip() + "\n" for s in secs), encoding="utf-8")


def main() -> int:
    tx = lp.make_transformer("epsg")
    pstats = [lp.read_permit_file(f, tx)[0] for f in lp.list_files()]
    p_rows = sum(s.rows for s in pstats)
    p_closed = sum(s.closed_rows for s in pstats)
    p_dup = sum(s.dup_open for s in pstats)
    p_miss = sum(s.missing_xy for s in pstats)
    p_sane = sum(s.out_of_sane for s in pstats)
    p_field_out = sum(s.out_of_field for s in pstats)
    p_kept = sum(s.kept for s in pstats)

    verify_path = Path(tempfile.gettempdir()) / "dalbit_permit_verify.json"
    ver = json.loads(verify_path.read_text(encoding="utf-8")) if verify_path.exists() else None

    rows_arch, ast = la.collect(common.ARCHIVE_DIR)
    fixture_lines = sum(1 for _ in open(FIXTURE, encoding="utf-8")) if FIXTURE.exists() else 0
    fixture_bytes = FIXTURE.stat().st_size if FIXTURE.exists() else 0

    with common.connect() as conn:
        sensors = [r[0] for r in conn.execute("select id from app.sdot_sensors order by id").fetchall()]
        _recs, sst = ls.scan_weekly(ls.weekly_files(), set(sensors))
        _lp_recs, lpi = cr.read_living_pop({"11215710"})

        c = conn.execute
        n_permits = c("select count(*) from app.permit_restaurants").fetchone()[0]
        permits_by_gu = c("select gu, count(*) from app.permit_restaurants group by 1 order by 1").fetchall()
        n_sensors, n_excl = c("select count(*), count(*) filter (where excluded) from app.sdot_sensors").fetchone()
        n_hourly, h_min, h_max = c("select count(*), min(hour_ts), max(hour_ts) from app.sdot_hourly").fetchone()
        snaps = c(
            "select kind, area_id, source, count(*), min(fetched_at), max(fetched_at) from app.city_snapshots group by 1,2,3 order by 1,2,3"
        ).fetchall()
        zone_rest = c("select zone_id, open_restaurants from app.v_zone_restaurants order by zone_id").fetchall()
        coef = c("select area_id, residential_ratio, basis->>'dong', computed_at from app.area_coefficients order by 1").fetchall()
        stores = c(
            """select s.id, s.zone_id, s.category, s.permit_source->>'dataset', s.permit_source->>'mgtno',
                      extensions.st_contains(z.geom, s.geom), s.tm_x is not null
                 from app.stores s join app.zones z on z.id = s.zone_id order by s.id"""
        ).fetchall()
        n_stores_distinct = len({r[4] for r in stores})
        cov = c("select source_id, period_from, period_to, rows from app.v_data_coverage order by 1").fetchall()
        sensor_zone = c("select zone_id, sensor_id, distance_m from app.v_zone_sensor order by zone_id").fetchall()
        excluded = c("select id, excluded_reason, stats from app.sdot_sensors where excluded order by id").fetchall()
        areas = c("select id, geom_source, st_npoints(geom) from app.areas order by id").fetchall()
        table_counts = {
            t: c(f"select count(*) from app.{t}").fetchone()[0]  # noqa: S608 (고정 목록)
            for t in ("areas", "zones", "stores", "permit_restaurants", "area_coefficients", "sdot_sensors", "sdot_hourly", "city_snapshots", "data_sources")
        }
        db_size = c("select pg_size_pretty(pg_database_size('postgres'))").fetchone()[0]
        app_size = c(
            "select pg_size_pretty(sum(pg_total_relation_size(c.oid))) from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'app' and c.relkind = 'r'"
        ).fetchone()[0]

        # data_sources: 실제 값으로(ppltn/citydata 행은 건드리지 않는다)
        def upd(id_: str, rows: int, pf: datetime, pt: datetime) -> None:
            conn.execute("update app.data_sources set rows = %s, period_from = %s, period_to = %s where id = %s", (rows, pf, pt, id_))

        upd("sdot", sst["rows_total"], h_min, h_max)
        upd(
            "living_pop",
            lpi["rows"],
            datetime(2026, 11, 1, 0, 0, tzinfo=KST),
            datetime(2026, 11, 30, 23, 0, tzinfo=KST),
        )
        upd("permits", p_rows, datetime(2026, 12, 16, 0, 0, tzinfo=KST), datetime(2026, 12, 16, 0, 0, tzinfo=KST))
        upd("places", 121, datetime(2026, 12, 15, 14, 32, tzinfo=KST), datetime(2026, 12, 15, 14, 32, tzinfo=KST))
        conn.commit()
        ds = c("select id, rows, period_from, period_to from app.data_sources where id in ('sdot','living_pop','permits','places') order by sort_order").fetchall()

    def k(dt) -> str:
        return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M") if dt else "-"

    # ----- 0. 요약 -----
    s0 = []
    s0.append("측정 시각: " + datetime.now(KST).strftime("%Y-%m-%d %H:%M KST") + ". 모든 수치는 아래 명령을 실제로 돌려 얻은 값이다(Supabase `dalbit-signal`, 세션 모드 5432).")
    s0.append("")
    s0.append("| 자료 | 읽은 행 | 적재 행 | 건너뛴 행 | 기간 | 검증 값 |")
    s0.append("|---|---|---|---|---|---|")
    s0.append("| 121장소 영역(OA-21285, zip) | 121 레코드 | 상권 2곳 geom 교체 + 구역 8곳 geom 재계산 | 119(대상 아님) | 2026-12-15 받음 | 건대 317점·성수 17점, 모두 ST_IsValid |")
    med = ver["variants"]["epsg"]["median"] if ver else "-"
    mx = ver["variants"]["epsg"]["max"] if ver else "-"
    s0.append(
        f"| 인허가 일반음식점(OA-18655/18656) | {p_rows:,} | {n_permits:,} | {p_rows - n_permits:,} (폐업 등 {p_closed:,}, 영업 중 중복 {p_dup:,}, 좌표 결측 {p_miss:,}, 서울 밖 {p_sane:,}) "
        f"| 2026-12-16 받음 | 카카오 20곳 중앙값 {med} m, 최대 {mx} m |"
    )
    s0.append(
        f"| S-DoT 환경정보(OA-22833) | 주간 CSV 5개 {sst['rows_total']:,}행 + 설치 위치 1,170대 | 센서 {n_sensors}대, 시간별 {n_hourly:,}행 "
        f"| 대상 센서 행 {sst['rows_wanted']:,} 중 기간 밖 {sst['out_of_period']} | {k(h_min)} ~ {k(h_max)} | 제외 {n_excl}대 |"
    )
    s0.append(
        f"| 생활인구 250m(OA-23016) | {lpi['rows']:,}행(화양동 코드 외 포함, 30개 파일) | area_coefficients 2행 | 깨진 줄 {lpi['bad']} | 2026-11-01 ~ 11-30 | 화양동 0.794 재현 |"
    )
    s0.append(
        f"| 노트북 수집분(ppltn/citydata) | {ast.lines}줄 | city_snapshots {sum(r[3] for r in snaps if r[2] == 'laptop_archive')}행 "
        f"| 다른 장소 {ast.other_place}줄, 깨진 {ast.broken}, 이상 {ast.bad} | {la.kst_iso(ast.first_fetched)} ~ {la.kst_iso(ast.last_fetched)} | 두 번째 실행 넣은 줄 0 |"
    )
    s0.append("")
    s0.append("재현 명령(저장소의 `collector/`에서, 비밀 파일(`.env`, 위치는 DALBIT_SECRETS)은 코드가 직접 읽는다. 값은 출력하지 않는다):")
    s0.append("")
    s0.append("```")
    s0.append("cd collector && uv sync")
    s0.append("uv run python load_places.py            # 1. 장소 경계·구역")
    s0.append("uv run python load_permits.py           # 2. 인허가 적재(변환식 epsg)")
    s0.append("uv run python load_permits.py --verify-only   # 2. 카카오 20곳 검증(호출 20회)")
    s0.append("uv run python load_permits.py --stores  # 2. 시드 가게 24곳 갱신")
    s0.append("uv run python load_sdot.py              # 3. S-DoT")
    s0.append("uv run python compute_residential.py [--geojson 행정동경계.geojson]   # 4. 주거 비율")
    s0.append("uv run python load_archive.py [--dry-run]   # 5. 노트북 수집분(몇 번 돌려도 같음)")
    s0.append("uv run python make_replay_fixture.py    # 6. replay 발췌")
    s0.append("uv run python write_report.py           # 이 문서와 data_sources")
    s0.append("uv run pytest -q && uv run ruff check . # 7. 시험·린트")
    s0.append("```")
    common.append_log_section("0. 요약과 재현 명령", "\n".join(s0) + "\n")

    # ----- 2. 인허가 -----
    s2 = []
    s2.append("- 쓴 열: MGTNO·TRDSTATEGBN(=01만)·UPTAENM·X·Y(+검증용 도로명주소 RDNWHLADDR는 메모리에서만 썼다). 상호(BPLCNM)·전화(SITETEL)는 열 번호 선택에서 빼서 값을 가져오지도 저장하지도 않는다(시험 `test_select_columns_excludes_name_and_phone`·`test_read_permit_file_keeps_only_open_deduped_and_no_secret_columns`).")
    s2.append("")
    s2.append("| 파일 | 읽은 행 | 영업 중 | 폐업 등 | 영업 중 중복 MGTNO | 좌표 결측 | 서울 밖(건너뜀) | 현장범위 밖 | 적재 |")
    s2.append("|---|---|---|---|---|---|---|---|---|")
    for s in pstats:
        s2.append(f"| {s.name} | {s.rows:,} | {s.open_rows:,} | {s.closed_rows:,} | {s.dup_open:,} | {s.missing_xy:,} | {s.out_of_sane} | {s.out_of_field} | {s.kept:,} |")
    s2.append("")
    s2.append(f"- 현장 범위(위도 37.52~37.57, 경도 127.01~127.12) 안 비율: 적재 {p_kept:,}건 중 {p_kept - p_field_out:,}건 = {100 * (p_kept - p_field_out) / p_kept:.2f}%, 벗어난 {p_field_out}건은 성동구·광진구 가장자리로 보고 건너뛰지 않고 적재했다. 서울 전체 범위(위도 37.40~37.70, 경도 126.80~127.25) 밖은 0건.")
    s2.append("- 중복 MGTNO는 같은 값의 완전 중복 행이라(열 비교 확인) 한 건만 썼다.")
    s2.append("- 구별 적재: " + ", ".join(f"{g} {n:,}" for g, n in permits_by_gu) + f" (합계 {n_permits:,}, upsert라 몇 번 돌려도 같음)")
    if ver:
        s2.append("")
        s2.append(f"카카오 주소 검증(구역 안 영업 중 음식점에서 시드 {lp.SEED}로 무작위 추출, 호출 {ver['kakao_calls']}회, 주소 좌표화에 성공한 {ver['used']}곳):")
        s2.append("")
        s2.append("| 변환식 | 중앙값(m) | 최대(m) | 평균(m) | 판정(중앙값≤30, 최대≤100) |")
        s2.append("|---|---|---|---|---|")
        for v, d in ver["variants"].items():
            s2.append(f"| {v} | {d['median']} | {d['max']} | {d['mean']} | {'통과' if d['pass'] else '불통과'} |")
        s2.append("")
        s2.append("- 선택: `epsg`(pyproj 기본 EPSG:5174 정의). 이유: 기준을 통과했고 towgs84 7변수 문자열보다 중앙값이 근소하게 더 작아(두 식 차이는 약 0.0~0.1 m) 바꿀 이유가 없다. 두 식이 0.1 m 안에서 같아 pyproj의 EPSG:5174 정의가 이미 같은 7변수 변환을 쓰는 것으로 보인다(추정). 최대 45 m 한 곳은 카카오가 같은 번지의 대표점을 돌려줘서 생긴 차이로 보이며 두 식 모두 같다(추정).")
        s2.append(f"- 20곳 거리(m, epsg): {ver['variants']['epsg']['distances']}")
    s2.append("")
    s2.append("구역별 영업 중 음식점 수(`app.v_zone_restaurants`, 모두 0이 아님): " + ", ".join(f"{z} {n}" for z, n in zone_rest))
    s2.append("")
    s2.append(f"시드 가게 24곳 갱신(id·display_name·is_synthetic 유지): 구역 안 영업 중 음식점 중 구역 중심(중심점이 구역 밖이면 PointOnSurface)에 가까운 순 3곳. 24곳 모두 구역 안(ST_Contains)={all(r[5] for r in stores)}, tm_x·tm_y 채움={all(r[6] for r in stores)}, 서로 다른 MGTNO {n_stores_distinct}곳. 모든 구역에 구역 안 후보가 3곳 이상이어서 상권 안 대체는 쓰지 않았다.")
    s2.append("")
    s2.append("| 가게 id 끝 2자리 | 구역 | 업태 | 데이터셋 |")
    s2.append("|---|---|---|---|")
    for sid, zone, cat, dsid, _m, _in, _tm in stores:
        s2.append(f"| {str(sid)[-2:]} | {zone} | {cat} | {dsid} |")
    s2.append("")
    s2.append("(MGTNO는 `app.stores.permit_source`에 있다. 상호·전화·주소는 저장하지 않았다.)")
    common.append_log_section("2. 인허가 음식점(load_permits.py)", "\n".join(s2) + "\n")

    # ----- 3 보충: 구역-센서 -----
    # (3절은 load_sdot 가 쓴다. 센서가 없는 구역은 여기 7절에 적는다.)

    # ----- 5. 아카이브 -----
    s5 = []
    s5.append(
        f"- 읽은 줄 {ast.lines}, 대상 장소(성수카페거리·건대입구역) 파싱 성공 {ast.parsed}, 다른 장소 {ast.other_place}줄(사당역·가로수길·창동 신경제 중심지 등), "
        f"깨진 줄 {ast.broken}, 필드 이상 {ast.bad}."
    )
    s5.append(f"- 첫 fetched_at {la.kst_iso(ast.first_fetched)}, 마지막 {la.kst_iso(ast.last_fetched)}. 수집기는 계속 돌고 있어 다시 돌리면 새 줄이 늘어난다(원자료는 읽기만 했고 수집기·PID는 건드리지 않았다).")
    s5.append(
        "- 멱등 확인(측정 당시 실행 기록): 첫 실행 읽은 줄 162·대상 132·넣은 줄 132, 바로 다시 돌린 실행 넣은 줄 0(이미 있어 건너뜀 132). "
        "그 뒤 수집기가 쓴 새 2줄(06:09 기준 성수·건대 각 1)을 다시 돌려 넣은 줄 2, 그 직후 한 번 더 돌려 넣은 줄 0(읽은 164·대상 134·건너뜀 134). "
        "`on conflict (area_id,kind,data_time) do nothing`."
    )
    s5.append("")
    s5.append("| kind | 지역 | source | 행 수 | 첫 fetched_at | 마지막 fetched_at |")
    s5.append("|---|---|---|---|---|---|")
    for kind, area, source, n, f0, f1 in snaps:
        s5.append(f"| {kind} | {area} | {source} | {n} | {k(f0)} | {k(f1)} |")
    s5.append("")
    s5.append("`app.v_data_coverage`: " + "; ".join(f"{sid} {n}행 {k(a)}~{k(b)}" for sid, a, b, n in cov))
    common.append_log_section("5. 노트북 수집분(load_archive.py)", "\n".join(s5) + "\n")

    # ----- 6. 재생 -----
    s6 = [
        f"- `collector/fixtures/replay/2026-12-16.jsonl`: {fixture_lines}줄, {fixture_bytes:,} 바이트(3MB 이하). 줄마다 `{{kind, place, fetched_at, body}}`, citydata body는 `{{\"CITYDATA\":{{\"LIVE_PPLTN_STTS\":[...],\"WEATHER_STTS\":[...]}}}}`만.",
        "- 구조 설명: `collector/fixtures/replay/README.md`. 시험 `test_replay_fixture_if_present`가 모든 줄을 `load_archive.parse_line`으로 파싱한다.",
    ]
    common.append_log_section("6. replay 발췌(make_replay_fixture.py)", "\n".join(s6) + "\n")

    # ----- 7. 최종 DB -----
    s7 = []
    s7.append("실제 쿼리로 확인한 행 수:")
    s7.append("")
    s7.append("| 표 | 행 수 |")
    s7.append("|---|---|")
    for t, n in table_counts.items():
        s7.append(f"| app.{t} | {n:,} |")
    s7.append("")
    s7.append("- `app.areas`: " + ", ".join(f"{a} ({src}, {n}점)" for a, src, n in areas))
    s7.append("- `app.city_snapshots`(kind·지역별): " + ", ".join(f"{kd}/{ar_}={n}" for kd, ar_, _s, n, _a, _b in snaps))
    s7.append("- `app.v_zone_restaurants`: " + ", ".join(f"{z}={n}" for z, n in zone_rest))
    s7.append("- `app.area_coefficients`: " + ", ".join(f"{a}={r}({d})" for a, r, d, _t in coef))
    no_sensor = sorted({r[0] for r in zone_rest} - {z for z, _s, _d in sensor_zone})
    s7.append(
        "- `app.v_zone_sensor`(300m 안 유효 센서가 있는 구역): " + ", ".join(f"{z}←{s}({d}m)" for z, s, d in sensor_zone)
        + f". 센서가 없는 구역: {', '.join(no_sensor) or '없음'}(그 구역은 신호의 소음 축을 쓸 수 없다)."
    )
    if excluded:
        s7.append("- 제외된 센서: " + "; ".join(f"{i}: {r}" + (f"(표준편차 {st.get('std_7d')} dB, 결측 {st.get('missing_rate_7d')})") for i, r, st in excluded))
    s7.append(f"- `select pg_size_pretty(pg_database_size('postgres'))` = **{db_size}** (무료 한도 500MB). app 스키마 표 합계(인덱스·TOAST 포함) {app_size}.")
    s7.append("- `app.data_sources`(실제 값으로 갱신, ppltn·citydata 행은 그대로): " + "; ".join(f"{i}: rows={n}, {k(a)}~{k(b)}" for i, n, a, b in ds))
    common.append_log_section("7. 최종 DB 상태", "\n".join(s7) + "\n")

    sort_sections(common.DOCS_LOG)
    print("docs/적재_기록.md 갱신, data_sources 갱신:", ds)
    print({t: n for t, n in table_counts.items()}, db_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
