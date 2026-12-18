"""시연 초기화(reset) 시험 — 당번표·회신 대기 시연 신고·처리 기록·기한·[QA시험] 목록.

단위 시험은 항상 돈다. DB 시험은 **로컬 시험 DB**(YJ_LOCAL_DB=postgresql://…@127.0.0.1:…)에서만 돈다(운영에는 붙지 않는다).
"""
from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.areas import YAJANG_IDS
from app.routers import demo
from tests.test_yajang_synthetic import _clean, _client, _counts, _q, needs_local_db

KST = demo.KST
AREAS = demo.DEMO_ROSTER_AREAS


def kst(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=KST).astimezone(UTC)


# ---------- 단위: 구간·칸 계산 ----------


@pytest.mark.parametrize(
    "now,w0,w1",
    [
        (kst(2026, 12, 18, 21, 17), kst(2026, 12, 18, 18), kst(2026, 12, 19, 6)),   # 밤: 오늘 18:00 ~ 내일 06:00
        (kst(2026, 12, 19, 3, 5), kst(2026, 12, 18, 18), kst(2026, 12, 19, 14)),    # 새벽: 어제 18:00부터, 지금 칸 + 12시간까지
        (kst(2026, 12, 18, 12, 0), kst(2026, 12, 18, 10), kst(2026, 12, 19, 6)),    # 낮: 지금 칸(10시)부터 오늘 밤을 지나 내일 06시까지
        (kst(2026, 12, 18, 23, 50), kst(2026, 12, 18, 18), kst(2026, 12, 19, 10)),
    ],
)
def test_roster_window_is_on_the_clock_and_covers_now(now, w0, w1):
    a, b, _ = demo.roster_window(now)
    assert (a, b) == (w0, w1)
    assert a <= now < b and b - now >= timedelta(hours=8)
    for t in (a, b):
        k = t.astimezone(KST)
        assert k.hour % 4 == 2 and k.minute == 0


@pytest.mark.parametrize("now", [kst(2026, 12, 18, 21, 17), kst(2026, 12, 19, 3, 5), kst(2026, 12, 18, 12), kst(2026, 12, 18, 23, 50), kst(2026, 12, 19, 5, 59)])
@pytest.mark.parametrize("pool", [["P", "B", "C"], ["P", "B"]])
def test_roster_plan_gapless_distinct_and_stage_phone_on_duty_in_seongsu(now, pool):
    plan = demo.roster_plan(now, {a: list(pool) for a in AREAS})
    w0, w1, _ = demo.roster_window(now)
    for _area, rows in plan.items():
        assert rows[0][0] == w0 and rows[-1][1] == w1
        assert all(rows[i][1] == rows[i + 1][0] for i in range(len(rows) - 1))  # 빈틈·겹침 없음
        assert all(r[1] - r[0] == timedelta(hours=4) for r in rows)
        assert all(r[3] != r[2] for r in rows)  # 예비가 주와 다름
        assert all(r[0].astimezone(KST).hour in (2, 6, 10, 14, 18, 22) for r in rows)
    here = {a: next(r for r in plan[a] if r[0] <= now < r[1]) for a in AREAS}
    assert here["seongsu-cafe"][2] == "P"  # 무대 휴대폰 = 지금 성수 당번
    assert here["kondae"][2] == "B"
    for s, k in zip(plan["seongsu-cafe"], plan["kondae"], strict=True):
        assert s[2] != k[2]  # 같은 시각에 같은 사람이 아님(복사본 아님)


def test_free_pieces_cuts_human_shift_and_drops_slivers():
    a, b = kst(2026, 12, 18, 22), kst(2026, 12, 19, 2)
    assert demo._free_pieces(a, b, []) == [(a, b)]
    assert demo._free_pieces(a, b, [(kst(2026, 12, 18, 23), kst(2026, 12, 19, 0))]) == [(a, kst(2026, 12, 18, 23)), (kst(2026, 12, 19, 0), b)]
    assert demo._free_pieces(a, b, [(kst(2026, 12, 18, 21), kst(2026, 12, 19, 1, 50))]) == []  # 남는 10분은 버림
    assert demo._free_pieces(a, b, [(kst(2026, 12, 18, 20), kst(2026, 12, 19, 3))]) == []


# ---------- DB(로컬 시험 DB 전용) ----------


async def _seed_duty():  # noqa: ANN202
    """당번 3명(김·박·최)과 settings.demo_duty. 로컬 시험 DB에서만 부른다."""
    import psycopg

    ids = {k: str(uuid4()) for k in ("duty", "duty2", "duty3")}
    names = {"duty": "김처리반", "duty2": "박처리반", "duty3": "최처리반"}
    async with await psycopg.AsyncConnection.connect(demo_local(), autocommit=True) as c:
        await c.execute("delete from app.duty_roster")
        await c.execute("set session_replication_role = replica")
        await c.execute("delete from app.roster_changes")
        await c.execute("delete from app.profiles where display_name like '%%처리반'")
        await c.execute("delete from auth.users where email like 'audd-%%@test.local'")
        for k, uid in ids.items():
            await c.execute("insert into auth.users (id, email) values (%s, %s)", (uid, f"audd-{k}@test.local"))
            await c.execute(
                "insert into app.profiles (user_id, role, display_name, area_ids) values (%s, 'duty', %s, '{seongsu-cafe,kondae}')", (uid, names[k])
            )
        await c.execute(
            "insert into app.settings (key, value, note) values ('demo_duty', %s::jsonb, 't') on conflict (key) do update set value = excluded.value",
            (f'{{"primary": "{ids["duty"]}", "backup": "{ids["duty2"]}"}}',),
        )
    return ids, names


def demo_local() -> str:
    from tests.test_yajang_synthetic import LOCAL

    return LOCAL


async def _roster_checks(now: datetime):  # noqa: ANN202
    rows = await _q("select area_id, starts_at, ends_at, user_id::text u, backup_user_id::text b from app.duty_roster order by area_id, starts_at")
    w0, w1, _ = demo.roster_window(now)
    by = {a: [r for r in rows if r["area_id"] == a and r["starts_at"] < w1 and r["ends_at"] > w0] for a in AREAS}
    for a, rs in by.items():
        assert rs, a
        assert rs[0]["starts_at"] == w0 and rs[-1]["ends_at"] == w1, (a, rs[0]["starts_at"], rs[-1]["ends_at"])
        for x, y in zip(rs, rs[1:], strict=False):
            assert x["ends_at"] == y["starts_at"], (a, x, y)  # 빈틈·겹침 없음
        assert all(r["starts_at"].astimezone(KST).hour in (2, 6, 10, 14, 18, 22) for r in rs)
    for x, y in zip(by["seongsu-cafe"], by["kondae"], strict=True):
        assert x["u"] != y["u"]
    return by


@needs_local_db
@pytest.mark.asyncio
async def test_reset_roster_repeat_switch_and_real_duty_rows_survive(monkeypatch):
    await _clean()
    ids, _ = await _seed_duty()
    try:
        # 사람이 직접 쓴 칸(roster_changes 'put')과, 같은 방식으로 만들어 둔 옛 토막(초기화가 남긴 3분짜리)
        t = datetime.now(UTC).replace(second=0, microsecond=0)
        w0, w1, _ = demo.roster_window(t)
        human = (w0 + timedelta(hours=9), w0 + timedelta(hours=10, minutes=30))  # 칸 경계와 어긋난 사람이 쓴 칸
        import psycopg

        async with await psycopg.AsyncConnection.connect(demo_local(), autocommit=True) as c:
            async with c.transaction():
                await c.execute(
                    "insert into app.duty_roster (area_id, starts_at, ends_at, user_id) values ('seongsu-cafe', %s, %s, %s)", (*human, ids["duty3"])
                )
                await c.execute(
                    "insert into app.roster_changes (area_id, from_at, to_at, reason, before_n, after_n) values ('seongsu-cafe', %s, %s, 'put', 0, 1)", human
                )
            await c.execute(
                "insert into app.duty_roster (area_id, starts_at, ends_at, user_id) values ('kondae', %s, %s, %s)",
                (w0 - timedelta(hours=30), w0 - timedelta(hours=30) + timedelta(minutes=3), ids["duty"]),
            )  # 옛 토막(사람이 쓴 칸 기록 없음)
        for switch in ("1", "1", "1", "0", "1", "1"):  # 같은 초기화 반복 + 스위치 끔/켬
            async with _client(monkeypatch, switch) as c:
                r = await c.post("/api/v1/demo/reset")
                assert r.status_code == 200, r.text
                assert len(r.json()["demo_case_ids"]) == 3
                assert r.json()["synthetic_count"] == (322 if switch == "1" else 195)
            by = await _roster_checks_human(t, human)
            assert await _counts() == ({"base": 195, "yj": 127} if switch == "1" else {"base": 195})
        left = await _q("select 1 from app.duty_roster where ends_at - starts_at < interval '15 minutes'")
        assert left == []  # 옛 3분 토막은 정리
        assert by  # noqa: S101
    finally:
        await _clean()
        await _q("delete from app.duty_roster")


async def _roster_checks_human(now: datetime, human: tuple[datetime, datetime]):  # noqa: ANN202
    rows = await _q("select starts_at, ends_at, user_id::text u from app.duty_roster where area_id = 'seongsu-cafe' order by starts_at")
    w0, w1, _ = demo.roster_window(now)
    inside = [r for r in rows if r["starts_at"] < w1 and r["ends_at"] > w0]
    assert any((r["starts_at"], r["ends_at"]) == human for r in inside), "사람이 쓴 칸이 지워졌다"
    for x, y in zip(inside, inside[1:], strict=False):
        assert x["ends_at"] <= y["starts_at"]  # 겹침 없음
        assert x["ends_at"] == y["starts_at"]  # 빈틈 없음(사람 칸이 그 자리를 채움)
    assert inside[0]["starts_at"] == w0 and inside[-1]["ends_at"] == w1
    kon = await _q("select starts_at, ends_at, user_id::text u from app.duty_roster where area_id = 'kondae' and starts_at < %s and ends_at > %s order by starts_at", w1, w0)
    assert kon[0]["starts_at"] == w0 and kon[-1]["ends_at"] == w1
    assert all(x["ends_at"] == y["starts_at"] for x, y in zip(kon, kon[1:], strict=False))
    return inside


@needs_local_db
@pytest.mark.asyncio
async def test_reset_roster_clean_without_human_rows_three_times(monkeypatch):
    await _clean()
    await _seed_duty()
    try:
        for _ in range(3):
            async with _client(monkeypatch, "1") as c:
                assert (await c.post("/api/v1/demo/reset")).status_code == 200
            await _roster_checks(datetime.now(UTC))
        n = await _q("select count(*)::int n from app.duty_roster")
        async with _client(monkeypatch, "1") as c:
            await c.post("/api/v1/demo/reset")
        assert (await _q("select count(*)::int n from app.duty_roster")) == n  # 같은 초기화는 칸 수가 늘지 않는다
    finally:
        await _clean()
        await _q("delete from app.duty_roster")


@needs_local_db
@pytest.mark.asyncio
async def test_reset_demo_cases_awaiting_reply_events_and_due_times(monkeypatch):
    await _clean()
    await _seed_duty()
    try:
        async with _client(monkeypatch, "1") as c:
            ids = None
            for _ in range(3):
                r = await c.post("/api/v1/demo/reset")
                assert r.status_code == 200, r.text
                ids = r.json()["demo_case_ids"]
            assert len(ids) == 3
            # 회신 대기 시연 신고: 성수카페거리, 조치 끝, AI 초안(기본 문안)이 채워짐, 회신은 아직
            rows = await _q(
                "select r.status::text s, r.area_id, r.reply_due_at - r.created_at as reply_window, r.replied_at, x.draft_text, x.draft_source, x.approved_at "
                "from app.reports r join app.replies x on x.report_id = r.id where r.id = %s",
                ids[2],
            )
            assert len(rows) == 1 and rows[0]["s"] == "resolved" and rows[0]["area_id"] == "seongsu-cafe"
            assert rows[0]["replied_at"] is None and rows[0]["approved_at"] is None and len(rows[0]["draft_text"]) >= 20
            assert rows[0]["draft_source"] == "template" and rows[0]["reply_window"] == timedelta(hours=24)
            d = (await c.get(f"/api/v1/reports/{ids[2]}")).json()
            assert d["status"] == "resolved" and d["replies"]["draft"]["text"] == rows[0]["draft_text"] and d["replies"]["approved"] == []
            assert [e["type"] for e in d["events"]] == ["received", "assigned", "acked", "resolved", "draft_created"]
            tab = (await c.get("/api/v1/reports?tab=awaiting_reply&limit=50")).json()
            assert ids[2] in {i["id"] for i in tab["items"]} and tab["counts"]["awaiting_reply"] == 1
            # 시간 이동은 그대로: +24시간이면 자치구 인계(회신 기한 24시간)
            assert (await c.post(f"/api/v1/demo/reports/{ids[0]}/age", json={"minutes": 1441})).json()["status"] == "escalated"
            await c.post(f"/api/v1/demo/reports/{ids[0]}/age", json={"minutes": 0})
            # B-10: 처리 중 시연 신고의 열람·조치 기한이 초기화 직후 지나지 않는다(규칙 값은 그대로, 기준 시각만 뒤로)
            due = await _q("select urgency::text u, ack_due_at - created_at a, action_due_at - ack_due_at g, reply_due_at - created_at rp from app.reports where id = any(%s) order by urgency::text desc", ids[:2])
            assert due[0]["u"] == "urgent" and timedelta(minutes=55) <= due[0]["a"] <= timedelta(minutes=70)
            assert due[1]["u"] == "normal" and due[1]["a"] >= timedelta(hours=4)
            assert all(x["rp"] == timedelta(hours=24) for x in due)
            assert due[0]["g"] == timedelta(minutes=20) and due[1]["g"] == timedelta(minutes=90)  # 긴급 30-10, 보통 120-30
            # 가상 신고마다 처리 기록: 인계 건엔 자동 인계, 회신 건엔 열람→조치→초안→회신
            n_syn = (await _q("select count(*)::int n from app.reports where is_synthetic and archived_at is null"))[0]["n"]
            assert n_syn == 322
            miss = await _q("select count(*)::int n from app.reports r where r.is_synthetic and r.archived_at is null and not exists (select 1 from app.report_events e where e.report_id = r.id)")
            assert miss[0]["n"] == 0
            esc = await _q("select r.id::text i from app.reports r where r.is_synthetic and r.archived_at is null and r.status = 'escalated' limit 1")
            ev = [e["type"] for e in (await c.get(f"/api/v1/reports/{esc[0]['i']}")).json()["events"]]
            assert ev == ["received", "assigned", "acked", "resolved", "auto_escalated"]
            rep = await _q("select r.id::text i from app.reports r where r.is_synthetic and r.archived_at is null and r.status = 'replied' limit 1")
            ev = (await c.get(f"/api/v1/reports/{rep[0]['i']}")).json()["events"]
            assert [e["type"] for e in ev] == ["received", "assigned", "acked", "resolved", "draft_created", "replied"]
            assert [e["at"] for e in ev] == sorted(e["at"] for e in ev)  # 시간순
            total = (await _q("select count(*)::int n from app.report_events e join app.reports r on r.id = e.report_id where r.is_synthetic and r.archived_at is null"))[0]["n"]
            await c.post("/api/v1/demo/reset")
            assert (await _q("select count(*)::int n from app.report_events e join app.reports r on r.id = e.report_id where r.is_synthetic and r.archived_at is null"))[0]["n"] == total
    finally:
        await _clean()
        await _q("delete from app.duty_roster")


@needs_local_db
@pytest.mark.asyncio
async def test_list_hides_is_test_reports_and_reset_archives_them(monkeypatch):
    await _clean()
    await _seed_duty()
    code = "SS2-Q" + "".join(secrets.choice("0123456789ABCDEFGHJKMNPQRSTVWXYZ") for _ in range(3))  # SS2-xxxx 형식
    try:
        await _q(
            "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, ack_due_at, action_due_at, reply_due_at, is_test) "
            "select %s, z.id, z.area_id, '[QA시험] 목록에 보이면 안 되는 글', 'noise', 'normal', 'noise', 'normal', 'assigned', d.ack_due, d.action_due, d.reply_due, true "
            "from app.zones z, app.due_times(now(), 'normal') d where z.id = 'SS-2'",
            code,
        )
        async with _client(monkeypatch, "0") as c:
            items = (await c.get("/api/v1/reports?limit=200")).json()
            assert all("[QA" not in (i.get("summary_ko") or "") and i["public_code"] != code for i in items["items"])
            assert (await _q("select archived_at is null as live from app.reports where public_code = %s", code))[0]["live"] is True  # 목록에서만 빠진다
            assert (await c.post("/api/v1/demo/reset")).status_code == 200
        assert (await _q("select archived_at is null as live from app.reports where public_code = %s", code))[0]["live"] is False  # 초기화는 보관 처리
    finally:
        await _q("update app.reports set archived_at = coalesce(archived_at, now()) where public_code = %s", code)
        await _clean()
        await _q("delete from app.duty_roster")
        assert set(YAJANG_IDS)
