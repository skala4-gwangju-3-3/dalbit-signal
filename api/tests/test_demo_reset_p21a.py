"""P21a(513d465) 이후 시연 초기화의 당번표 재구성 점검 — 연속 초기화·시간 이동에도 칸이 쌓이지 않고, 사람이 쓴 칸이 남고, 시연 당번 알림이 맞는가.
로컬 시험 DB(YJ_LOCAL_DB) 전용. 수치는 `-s` 로 돌리면 출력한다.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core import db
from app.routers import demo
from tests.test_demo_reset_local import AREAS, _seed_duty
from tests.test_yajang_synthetic import _clean, _client, _q, needs_local_db

KST = demo.KST


def _kst(y, mo, d, h, mi=0) -> datetime:  # noqa: ANN001
    return datetime(y, mo, d, h, mi, tzinfo=KST).astimezone(UTC)


async def _rebuild(monkeypatch, now: datetime) -> None:  # noqa: ANN001
    """초기화가 쓰는 당번표 재구성을 '지금' = now 로 한 번(엔드포인트는 실제 현재 시각만 쓰므로 시간 이동은 이 함수로)."""
    async with _client(monkeypatch, "1"):
        async with db.tx() as conn:
            await demo.rebuild_demo_roster(conn, None, now)


async def _stats() -> dict:  # noqa: ANN202
    n = (await _q("select count(*)::int n from app.duty_roster where area_id = any(%s)", AREAS))[0]["n"]
    short = (await _q("select count(*)::int n from app.duty_roster where ends_at - starts_at < interval '15 minutes'"))[0]["n"]
    ov = (await _q(
        "select count(*)::int n from app.duty_roster a join app.duty_roster b on a.area_id = b.area_id and a.id < b.id and a.starts_at < b.ends_at and b.starts_at < a.ends_at"
    ))[0]["n"]
    return {"rows": n, "short": short, "overlap": ov}


@needs_local_db
@pytest.mark.asyncio
async def test_p21a_repeated_and_time_shifted_resets_do_not_pile_up_roster(monkeypatch, capsys):
    await _clean()
    ids, _ = await _seed_duty()
    t0 = datetime.now(UTC).replace(second=0, microsecond=0)
    w0, w1, _c = demo.roster_window(t0)
    # 사람이 직접 쓴 근무 칸 2개(roster_changes 'put' 과 같은 created_at) — 윈도 안과 다음 날
    human = [("seongsu-cafe", w0 + timedelta(hours=9), w0 + timedelta(hours=10, minutes=30)), ("kondae", w0 + timedelta(hours=26), w0 + timedelta(hours=28))]
    import psycopg

    from tests.test_demo_reset_local import demo_local

    async with await psycopg.AsyncConnection.connect(demo_local(), autocommit=True) as c:
        for area, a, b in human:
            async with c.transaction():
                await c.execute("insert into app.duty_roster (area_id, starts_at, ends_at, user_id) values (%s, %s, %s, %s)", (area, a, b, ids["duty3"]))
                await c.execute("insert into app.roster_changes (area_id, from_at, to_at, reason, before_n, after_n) values (%s, %s, %s, 'put', 0, 1)", (area, a, b))
    try:
        series = []
        # 같은 시각 3번 → 1시간 뒤 → 4시간 뒤 → 이튿날 → 이틀 뒤 → 다시 처음 시각 → 3번 더(총 10번)
        for shift_h in (0, 0, 0, 1, 4, 30, 54, 0, 0, 0):
            await _rebuild(monkeypatch, t0 + timedelta(hours=shift_h))
            s = await _stats()
            series.append((shift_h, s["rows"], s["short"], s["overlap"]))
            assert s["short"] == 0 and s["overlap"] == 0, (shift_h, s)  # 15분 미만 토막·겹침 없음
        rows_after = [r[1] for r in series]
        # 같은 시각 연속 초기화는 칸 수가 변하지 않는다
        assert rows_after[0] == rows_after[1] == rows_after[2], series
        assert rows_after[-1] == rows_after[-2] == rows_after[-3], series
        # 시간을 오래 옮겨도 칸 수가 무한히 늘지 않는다(최대치 안: 윈도 20~28칸×2상권 + 옛 윈도 꼬리 몇 개)
        assert max(rows_after) <= 200, series
        # 사람이 쓴 칸은 그대로
        for area, a, b in human:
            got = await _q("select user_id::text u from app.duty_roster where area_id = %s and starts_at = %s and ends_at = %s", area, a, b)
            assert got and got[0]["u"] == ids["duty3"], (area, a)
        n_changes = (await _q("select count(*)::int n from app.roster_changes where reason = 'demo_reset'"))[0]["n"]
        with capsys.disabled():
            print(f"\n[P21a] 10회(시간 이동 포함) 칸 수(이동h, 행, 15분미만, 겹침): {series}; demo_reset 기록 {n_changes}행(회당 2행, 기록 표는 추가만)")
        # 시연 당번 알림: 지금 초기화하면 성수 시연 신고의 당번 알림 수신자가 무대 휴대폰(primary) 한 명
        async with _client(monkeypatch, "1") as cl:
            r = await cl.post("/api/v1/demo/reset")
            assert r.status_code == 200, r.text
            ids3 = r.json()["demo_case_ids"]
        for rid in ids3[:3]:  # 성수카페거리 2구역 시연 신고 3건
            nid = (await _q("select id from app.notifications where report_id = %s and kind = 'new_report' and target_role = 'duty'", rid))
            if not nid:
                continue
            rec = await _q("select user_id::text u, role from app.push_recipients(%s, now())", nid[0]["id"])
            assert {x["u"] for x in rec} == {ids["duty"]} and {x["role"] for x in rec} == {"duty"}, rec
        # 건대는 지금 칸이 예비 당번(backup)
        k = await _q("select user_id::text u from app.duty_roster where area_id = 'kondae' and starts_at <= now() and ends_at > now()")
        assert [x["u"] for x in k] == [ids["duty2"]]
        # 한 번 더 같은 시각이면 칸 수는 그대로
        before = (await _stats())["rows"]
        async with _client(monkeypatch, "1") as cl:
            await cl.post("/api/v1/demo/reset")
        assert (await _stats())["rows"] == before
    finally:
        await _clean()
        await _q("delete from app.duty_roster")
