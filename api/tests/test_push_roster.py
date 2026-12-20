"""웹 푸시·당번표 시험.

- DB 함수(받는 사람 계산·교대 알림·기한 알림·시연 +24시간)는 실제 Supabase 에서 한 트랜잭션 안에 만들고 롤백한다(남는 것 없음).
  시각은 2027년으로 옮겨 이번 주 실제 근무 칸과 섞이지 않게 한다.
- API(설정·기기 등록·시험 알림·주민 등록·당번표·현황 요약·알림 목록)는 TestClient 로 부르고, 만든 기기·근무 칸은 끝에 지운다.
  푸시 서비스는 httpx.MockTransport 로 바꿔 끼운다(실제 기기를 울리지 않는다).
"""
from __future__ import annotations

import asyncio
import json
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.core import appsettings
from app.domain.push import service as push
from app.domain.push.webpush import b64u_encode
from app.main import app
from app.routers import ops as ops_router
from tests.conftest import needs_db, session_dsn
from tests.contract import validate_response
from tests.test_flow import _login, post_report

KST = timezone(timedelta(hours=9))
CROCK = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


# ---- 순수 단위 시험 ----------------------------------------------------------------
@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://web.push.apple.com/QGz", True),
        ("https://updates.push.services.mozilla.com/wpush/v2/x", True),
        ("https://foo.push.services.mozilla.com/wpush/v2/x", True),
        ("https://db5p.notify.windows.com/w/?token=x", True),
        ("http://fcm.googleapis.com/fcm/send/abc", False),  # https 만
        ("https://evil.example.com/fcm.googleapis.com", False),
        ("https://fcm.googleapis.com.evil.com/x", False),
        ("https://push.apple.com/x", False),  # 접미사 앞에 이름이 있어야
        ("https://evilpush.apple.com/x", False),
        ("https://user:pw@fcm.googleapis.com/x", False),
        ("https://fcm.googleapis.com:8443/x", False),
        ("https://127.0.0.1/x", False),
        ("https://169.254.169.254/latest", False),
        ("https://localhost/x", False),
        ("https://fcm.googleapis.com/x\r\nHost: a", False),
        ("ftp://fcm.googleapis.com/x", False),
    ],
)
def test_endpoint_allowlist(url, ok):
    assert push.endpoint_ok(url) is ok


def _row(**kw):
    t0 = datetime(2027, 3, 10, 13, 30, tzinfo=UTC)  # 22:30 KST
    base = {
        "id": 1, "kind": "new_report", "report_id": "r1", "zone_name": "성수카페거리 2구역", "area_name": "성수카페거리", "category": "noise",
        "urgency": "normal", "created_at": t0, "ack_due_at": t0 + timedelta(minutes=30), "action_due_at": t0 + timedelta(hours=2),
        "reply_due_at": t0 + timedelta(hours=24), "count": None, "starts_at": None, "ends_at": None, "dedupe_key": None,
        # 아래는 알림 글에 절대 나오면 안 되는 값
        "text_masked": "비밀본문 010-1234-5678", "summary_ko": "비밀요약", "display_name": "홍길동",
    }
    base.update(kw)
    return base


def test_payload_texts_and_no_private_fields():
    p = push.staff_payload(_row(), "merchant")
    assert p == {"title": "새 민원 · 성수카페거리 2구역", "body": "소음 · 23:00까지 열람", "url": "/m?report=r1", "tag": "new_report-r1"}
    u = push.staff_payload(_row(urgency="urgent", ack_due_at=_row()["created_at"] + timedelta(minutes=10)), "ops")
    assert u["body"] == "긴급 · 10분 안에 열람" and u["url"] == "/ops?report=r1"
    s = push.staff_payload(_row(kind="shift_start", report_id=None, starts_at=datetime(2027, 3, 10, 13, tzinfo=UTC), ends_at=datetime(2027, 3, 10, 17, tzinfo=UTC), dedupe_key="k"), "duty")
    assert s["title"] == "곧 근무 시작" and s["body"] == "성수카페거리 22:00~02:00" and s["url"] == "/m"
    h = push.staff_payload(_row(kind="handover", report_id=None, count=2, starts_at=datetime(2027, 3, 10, 13, tzinfo=UTC), dedupe_key="h"), "duty")
    assert h["title"] == "넘겨받은 미처리 2건"
    g = push.staff_payload(_row(kind="duty_gap", report_id=None, starts_at=datetime(2027, 3, 10, 17, tzinfo=UTC), ends_at=datetime(2027, 3, 10, 21, tzinfo=UTC), dedupe_key="g"), "ops")
    assert g["title"] == "상생지원단 빈 시간" and g["body"] == "성수카페거리 02:00~06:00" and g["url"] == "/ops"
    r = push.resident_payload("SS2-7K4M", "/s/SS2-7K4M?t=" + "a" * 32, "final")
    assert r["title"] == "회신이 왔어요" and r["body"] == "민원 SS2-7K4M" and r["url"].startswith("/s/SS2-7K4M?t=")
    for kind in ("new_report", "ack_overdue", "action_overdue", "reply_due_4h", "reply_due_1h", "escalated", "review_needed", "zone_alert"):
        blob = json.dumps(push.staff_payload(_row(kind=kind), "duty"), ensure_ascii=False)
        assert "비밀" not in blob and "010-" not in blob and "홍길동" not in blob


def test_classify_status():
    assert [push.classify(s) for s in (201, 200, 404, 410, 413, 429, 500, None)] == ["ok", "ok", "gone", "gone", "fail", "transient", "transient", "transient"]  # 5xx·429·시간 초과는 구독을 건드리지 않는 일시 장애(A-07)


def test_brief_text_limits():
    now = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)  # 23:00 KST 금
    since = ops_router.night_start(now)
    assert since.astimezone(KST).strftime("%m-%d %H:%M") == "12-18 18:00"
    assert ops_router.night_start(datetime(2026, 12, 18, 18, 0, tzinfo=UTC)).astimezone(KST).strftime("%m-%d %H:%M") == "12-18 18:00"  # 03시 → 전날 18시
    assert ops_router.night_start(datetime(2026, 12, 18, 6, 0, tzinfo=UTC)).astimezone(KST).strftime("%m-%d %H:%M") == "12-17 18:00"  # 15시 → 어제 18시
    t = ops_router.brief_text(now, since, {"total": 4, "done": 3, "waiting": 1, "overdue": 0}, ["성수카페거리 김상생(22:00~02:00)"], {"red": 0, "yellow": 2},
                              "https://dalbit-signal.vercel.app/ops")
    assert t.splitlines() == [
        "달빛신호등 운영 현황 · 12/18(금) 23:00", "18:00부터 민원 4건 · 처리 3 · 대기 1 · 기한 지남 0", "지금 상생지원단 · 성수카페거리 김상생(22:00~02:00)",
        "신호 · 노랑 2구역", "자세히 보기 https://dalbit-signal.vercel.app/ops",
    ]
    long = ops_router.brief_text(now, since, {"total": 1, "done": 0, "waiting": 1, "overdue": 1}, ["가" * 300, "나" * 300], None, "https://x/ops")
    assert len(long) <= 600 and long.endswith("자세히 보기 https://x/ops")


# ---- DB 함수(롤백) ---------------------------------------------------------------
pytestmark_db = needs_db


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    c = psycopg.connect(session_dsn())
    yield c
    c.rollback()
    c.close()


def _kst(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=KST)


def _people(c: psycopg.Connection, role: str, area: str) -> set[str]:
    return {str(r[0]) for r in c.execute("select user_id from app.profiles where role = %s and active and %s = any(area_ids)", (role, area))}


def _duty_ids(c: psycopg.Connection) -> tuple[str, str, str]:
    dd = c.execute("select value from app.settings where key = 'demo_duty'").fetchone()
    assert dd, "settings.demo_duty 없음(scripts/seed_accounts.py 를 먼저)"
    p, b = dd[0]["primary"], dd[0]["backup"]
    third = c.execute("select user_id::text from app.profiles where role = 'duty' and active and user_id::text not in (%s, %s) and 'seongsu-cafe' = any(area_ids) limit 1", (p, b)).fetchone()
    assert third, "세 번째 상생지원단 계정 없음"
    return p, b, third[0]


def _report(c: psycopg.Connection, zone: str, created: datetime, urgency: str = "normal", text: str = "시험 민원", **flags) -> str:
    prefix = zone.replace("-", "")
    code = prefix + "-" + "".join(secrets.choice(CROCK) for _ in range(4))
    cols = ", ".join(flags)
    vals = ", ".join(["%s"] * len(flags))
    row = c.execute(
        "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, created_at,"
        f" ack_due_at, action_due_at, reply_due_at{', ' + cols if cols else ''})"
        " select %s, z.id, z.area_id, %s, 'noise', %s::app.urgency, 'noise', %s::app.urgency, 'assigned', %s, d.ack_due, d.action_due, d.reply_due"
        f"{', ' + vals if vals else ''} from app.zones z, app.due_times(%s, %s::app.urgency) d where z.id = %s returning id",
        (code, text, urgency, urgency, created, *flags.values(), created, urgency, zone),
    ).fetchone()
    assert row is not None
    return str(row[0])


def _notif(c: psycopg.Connection, rid: str | None, kind: str, role: str | None = None, store: str | None = None, user: str | None = None, area: str | None = None) -> int:
    return int(c.execute(
        "insert into app.notifications (report_id, kind, target_role, target_store_id, target_user_id, area_id) values (%s,%s,%s,%s,%s,%s) returning id",
        (rid, kind, role, store, user, area),
    ).fetchone()[0])  # type: ignore[index]


def _to(c: psycopg.Connection, nid: int, at: datetime) -> set[tuple[str, str]]:
    return {(str(r[0]), r[1]) for r in c.execute("select distinct user_id, role from app.push_recipients(%s, %s)", (nid, at))}


def _shift(c: psycopg.Connection, area: str, a: datetime, b: datetime, user: str, backup: str | None, created: datetime | None = None) -> None:
    c.execute(
        "insert into app.duty_roster (area_id, starts_at, ends_at, user_id, backup_user_id, created_at) values (%s,%s,%s,%s,%s,%s)",
        (area, a, b, user, backup, created or a - timedelta(days=3)),
    )


@needs_db
def test_recipients_primary_backup_gap_and_unused_area(conn):
    d1, d2, d3 = _duty_ids(conn)
    area = "seongsu-cafe"
    _shift(conn, area, _kst("2027-03-10T22:00"), _kst("2027-03-11T02:00"), d2, d3)
    rid = _report(conn, "SS-2", _kst("2027-03-10T22:30"))
    at = _kst("2027-03-10T22:31")
    # 지금 칸의 주 당번만(새 신고) / 기한 임박·지남은 예비도
    assert _to(conn, _notif(conn, rid, "new_report", "duty"), at) == {(d2, "duty")}
    assert _to(conn, _notif(conn, rid, "ack_overdue", "duty"), at) == {(d2, "duty"), (d3, "duty")}
    assert _to(conn, _notif(conn, rid, "reply_due_1h", "duty"), at) == {(d2, "duty"), (d3, "duty")}
    assert _to(conn, _notif(conn, rid, "reply_due_4h", "duty"), at) == {(d2, "duty")}
    # 근무 칸을 쓰는데 지금 빈 시간(03시) → 그 상권 당번 전원 + 운영
    gap = _to(conn, _notif(conn, rid, "action_overdue", "duty"), _kst("2027-03-11T03:00"))
    assert gap == {(u, "duty") for u in _people(conn, "duty", area)} | {(u, "ops") for u in _people(conn, "ops", area)}
    assert {d1, d2, d3} <= {u for u, _ in gap}
    # 근무 칸을 쓰지 않는 상권(가로수길, 이 시각 앞뒤 7일 칸 없음) → 그 상권 당번 전원, 운영은 아님
    rg = _report(conn, "GR-1", _kst("2027-03-10T22:30"))
    assert conn.execute("select app.roster_used('garosu', %s)", (at,)).fetchone()[0] is False  # type: ignore[index]
    assert _to(conn, _notif(conn, rg, "new_report", "duty"), at) == {(u, "duty") for u in _people(conn, "duty", "garosu")}


@needs_db
def test_recipients_ops_gu_store_and_excluded(conn):
    at = _kst("2027-03-10T22:31")
    rid = _report(conn, "SS-2", _kst("2027-03-10T22:30"))
    urgent = _report(conn, "SS-2", _kst("2027-03-10T22:30"), urgency="urgent")
    ops_set = {(u, "ops") for u in _people(conn, "ops", "seongsu-cafe")}
    gu_set = {(u, "gu") for u in _people(conn, "gu", "seongsu-cafe")}
    assert ops_set and gu_set
    assert _to(conn, _notif(conn, rid, "new_report", "ops"), at) == set()  # 운영: 보통 새 신고는 알림함만
    assert _to(conn, _notif(conn, urgent, "new_report", "ops"), at) == ops_set  # 긴급은 푸시
    for kind in ("ack_overdue", "action_overdue", "escalated"):
        assert _to(conn, _notif(conn, rid, kind, "ops"), at) == ops_set
    assert _to(conn, _notif(conn, rid, "reply_due_4h", "ops"), at) == set()
    assert _to(conn, _notif(conn, rid, "escalated", "gu"), at) == gu_set
    assert _to(conn, _notif(conn, rid, "action_overdue", "gu"), at) == set()
    store = conn.execute("select store_id from app.profiles where role = 'merchant' and active limit 1").fetchone()[0]  # type: ignore[index]
    merchants = {(str(r[0]), "merchant") for r in conn.execute("select user_id from app.profiles where store_id = %s and active", (store,))}
    assert _to(conn, _notif(conn, rid, "new_report", store=str(store)), at) == merchants
    # 가상(합성)·체험·보관·시험(is_test) 신고는 푸시 안 함
    for flags in ({"is_synthetic": True}, {"is_sandbox": True}, {"archived_at": _kst("2027-03-10T22:40")}, {"is_test": True}):
        x = _report(conn, "SS-2", _kst("2027-03-10T22:30"), urgency="urgent", **flags)
        assert _to(conn, _notif(conn, x, "new_report", "ops"), at) == set()
    # QB-03: 글 머리말만으로는 빠지지 않는다(시민이 공개 접수로 흉내 낼 수 있다). 빠지는 기준은 서버 표식 is_test 뿐
    q = _report(conn, "SS-2", _kst("2027-03-10T22:30"), urgency="urgent", text="[QA시험] 시민이 단 글머리")
    assert _to(conn, _notif(conn, q, "new_report", "ops"), at) == ops_set
    assert _to(conn, _notif(conn, q, "new_report", store=str(store)), at) == merchants


def _rows(c: psycopg.Connection, kind: str, area: str) -> list[tuple]:
    return c.execute(
        "select target_user_id::text, target_role, count, starts_at from app.notifications where kind = %s and area_id = %s and voided_at is null"
        " and starts_at >= '2027-04-01' order by 1 nulls last", (kind, area),
    ).fetchall()


@needs_db
def test_roster_tick_three_kinds_no_duplicates_and_shift_boundary(conn):
    _d1, d2, d3 = _duty_ids(conn)
    area = "garosu"  # 실제 근무 칸이 없는 상권(2027년 시각이라 이번 주 칸과도 안 섞인다)
    _shift(conn, area, _kst("2027-04-10T18:00"), _kst("2027-04-10T22:00"), d3, None)
    _shift(conn, area, _kst("2027-04-10T22:00"), _kst("2027-04-11T02:00"), d2, d3)
    _report(conn, "GR-1", _kst("2027-04-10T21:59"))  # 교대 1분 전 신고
    # ① 시작 10분 전: 주·예비 각자 shift_start, 두 번 돌려도 한 번
    conn.execute("select app.roster_tick(%s)", (_kst("2027-04-10T21:51"),))
    conn.execute("select app.roster_tick(%s)", (_kst("2027-04-10T21:55"),))
    ss = _rows(conn, "shift_start", area)
    assert sorted(r[0] for r in ss) == sorted([d2, d3]) and all(r[3] == _kst("2027-04-10T22:00") for r in ss)
    # ② 22:00 시작: 새 당번에게 미처리 건수(21:59 신고 포함) handover, 한 번만
    conn.execute("select app.roster_tick(%s)", (_kst("2027-04-10T22:00"),))
    conn.execute("select app.roster_tick(%s)", (_kst("2027-04-10T22:01"),))
    ho = _rows(conn, "handover", area)
    assert len(ho) == 1 and ho[0][0] == d2 and ho[0][2] >= 1
    # ③ 12시간 안 빈 시간(02:00~06:00) → 운영에게 duty_gap 한 번(자연 경계 시작이라 매분 새로 안 생김)
    gaps = _rows(conn, "duty_gap", area)
    assert len(gaps) == 1 and gaps[0][1] == "ops" and gaps[0][3] == _kst("2027-04-11T02:00")
    conn.execute("select app.roster_tick(%s)", (_kst("2027-04-10T23:30"),))
    assert len(_rows(conn, "duty_gap", area)) == 1
    keys = [r[0] for r in conn.execute("select dedupe_key from app.notifications where area_id = %s and starts_at >= '2027-04-01'", (area,))]
    assert len(keys) == len(set(keys)) == 4 and f"gap:{area}:{int(_kst('2027-04-11T02:00').timestamp())}" in keys


@needs_db
def test_handover_skipped_for_shift_made_on_the_spot(conn):
    _d1, d2, _d3 = _duty_ids(conn)
    _report(conn, "GR-1", _kst("2027-04-20T21:00"))
    _shift(conn, "garosu", _kst("2027-04-20T22:00"), _kst("2027-04-21T02:00"), d2, None, created=_kst("2027-04-20T22:00"))  # 시연 초기화처럼 '지금부터'
    conn.execute("select app.roster_tick(%s)", (_kst("2027-04-20T22:01"),))
    assert conn.execute("select count(*) from app.notifications where kind = 'handover' and area_id = 'garosu' and starts_at = %s", (_kst("2027-04-20T22:00"),)).fetchone()[0] == 0  # type: ignore[index]


@needs_db
def test_duty_gaps_function(conn):
    d1, _d2, _d3 = _duty_ids(conn)
    _shift(conn, "garosu", _kst("2027-05-01T18:00"), _kst("2027-05-01T23:00"), d1, None)
    _shift(conn, "garosu", _kst("2027-05-02T00:00"), _kst("2027-05-02T06:00"), d1, None)
    g = conn.execute("select starts_at, ends_at from app.duty_gaps('garosu', %s, %s)", (_kst("2027-05-01T17:00"), _kst("2027-05-02T05:00"))).fetchall()
    assert g == [(_kst("2027-05-01T23:00"), _kst("2027-05-02T00:00"))]


@needs_db
def test_sla_overdue_goes_to_duty_and_ops(conn):
    rid = _report(conn, "SS-2", _kst("2027-03-10T21:00"))
    conn.execute("select app.sla_tick(%s, %s)", (rid, _kst("2027-03-10T23:30")))
    got = {(r[0], r[1]) for r in conn.execute("select kind, target_role from app.notifications where report_id = %s and voided_at is null", (rid,))}
    assert {("ack_overdue", "duty"), ("ack_overdue", "ops"), ("action_overdue", "ops"), ("action_overdue", "duty")} <= got


@needs_db
def test_demo_age_24h_escalates_even_after_progress_note(conn):
    """운영 시험에서 드러난 문제: 시연 신고에 진행 안내가 먼저 가 있으면 +24시간에도 인계가 안 됐다."""
    now = conn.execute("select now()").fetchone()[0]  # type: ignore[index]
    rid = _report(conn, "SS-2", now, is_demo_case=True)
    conn.execute("insert into app.replies (report_id, lang, approved_text, approved_kind, approved_at) values (%s, 'ko', '진행 안내입니다', 'progress', now())", (rid,))
    conn.execute("update app.reports set replied_at = now() where id = %s", (rid,))
    conn.execute("select app.demo_age(%s, 1441, null)", (rid,))
    st = conn.execute("select status::text from app.reports where id = %s", (rid,)).fetchone()[0]  # type: ignore[index]
    assert st == "escalated"
    kinds = {(r[0], r[1]) for r in conn.execute("select kind, target_role from app.notifications where report_id = %s and voided_at is null", (rid,))}
    assert ("escalated", "gu") in kinds and ("escalated", "ops") in kinds
    conn.execute("select app.demo_age(%s, 0, null)", (rid,))  # 되돌리기
    assert conn.execute("select status::text from app.reports where id = %s", (rid,)).fetchone()[0] == "assigned"  # type: ignore[index]
    # +20시간은 인계하지 않는다
    conn.execute("select app.demo_age(%s, 1200, null)", (rid,))
    assert conn.execute("select status::text from app.reports where id = %s", (rid,)).fetchone()[0] == "assigned"  # type: ignore[index]


# ---- API(TestClient) ---------------------------------------------------------------
@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def duty(client):
    return _login(client, "duty")


@pytest.fixture(scope="module")
def ops(client):
    return _login(client, "ops")


@pytest.fixture(scope="module")
def merchant(client):
    return _login(client, "merchant1")


@pytest.fixture(scope="module")
def gu(client):
    return _login(client, "gu")


def _sub_keys() -> dict[str, str]:
    k = ec.generate_private_key(ec.SECP256R1())
    pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return {"p256dh": b64u_encode(pub), "auth": b64u_encode(secrets.token_bytes(16))}


def _fake_endpoint() -> str:
    return f"https://fcm.googleapis.com/fcm/send/qa-{uuid.uuid4().hex}"


def _db(q: str, params=None):
    with psycopg.connect(session_dsn(), autocommit=True) as c:
        cur = c.execute(q, params)
        return cur.fetchall() if cur.description else []


@pytest.fixture
def endpoints() -> Iterator[list[str]]:
    made: list[str] = []
    yield made
    if made:
        _db("delete from app.push_subscriptions where endpoint = any(%s)", (made,))


@pytest.fixture
def mock_push(monkeypatch):
    calls: list[httpx.Request] = []
    status: dict[str, int] = {"code": 201}  # 기본 응답 코드, 주소별로 바꾸려면 status[주소] = 코드

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(status.get(str(req.url), status["code"]))

    monkeypatch.setattr(push, "TRANSPORT", httpx.MockTransport(handler))
    return calls, status


def _delete(who, url: str, body: dict):
    h = who._h({}) if hasattr(who, "_h") else {}
    c = who.client if hasattr(who, "client") else who
    return c.request("DELETE", url, json=body, headers=h)


@needs_db
def test_push_config_and_switch(client, monkeypatch):
    r = client.get("/api/v1/public/push/config")
    assert r.status_code == 200 and "max-age=30" in r.headers["cache-control"]
    validate_response("getPushConfig", 200, r.json())
    assert r.json() == {"enabled": True, "vapid_public_key": push.keys()[0]}  # type: ignore[index]

    async def off(key, default=None):
        return {"enabled": False} if key == "push" else default

    monkeypatch.setattr(push.appsettings, "get", off)
    r = client.get("/api/v1/public/push/config")
    assert r.json()["enabled"] is False
    monkeypatch.setenv("WEB_PUSH_SUBJECT", "")
    monkeypatch.setattr(push.appsettings, "get", appsettings.get)
    assert client.get("/api/v1/public/push/config").json() == {"enabled": False, "vapid_public_key": None}  # 키 하나라도 없으면 꺼짐


@needs_db
def test_staff_subscribe_ssrf_test_push_and_cleanup_rules(client, duty, merchant, endpoints, mock_push, monkeypatch):
    calls, status = mock_push
    for bad in ("http://fcm.googleapis.com/fcm/send/x", "https://evil.example.com/push", "https://169.254.169.254/latest/meta-data"):
        r = duty.post("/api/v1/push/subscriptions", json={"endpoint": bad, "keys": _sub_keys()})
        assert r.status_code == 422, bad
        validate_response("addPushSubscription", 422, r.json())
    r = duty.post("/api/v1/push/subscriptions", json={"endpoint": _fake_endpoint(), "keys": {"p256dh": "AAAA", "auth": "BBBB"}})
    assert r.status_code == 422  # 키 모양이 틀림
    assert client.post("/api/v1/push/subscriptions", json={"endpoint": _fake_endpoint(), "keys": _sub_keys()}).status_code == 401

    ep = _fake_endpoint()
    endpoints.append(ep)
    r = duty.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()})
    assert r.status_code == 204
    # 다른 직원이 이미 쓰는 endpoint 는 가로챌 수 없다(L36). 기기를 넘기려면 이전 계정이 로그아웃·해제(구독 삭제)해야 한다.
    assert merchant.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()}).status_code == 409
    owner = _db("select p.role::text from app.push_subscriptions s join app.profiles p on p.user_id = s.user_id where s.endpoint = %s", (ep,))
    assert owner == [("duty",)]
    assert duty.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()}).status_code == 204

    # 시험 알림: 성공 → 보낸 요청이 aes128gcm·VAPID 모양
    r = duty.post("/api/v1/push/test")
    assert r.status_code == 200
    validate_response("sendTestPush", 200, r.json())
    assert r.json()["devices"] >= 1 and r.json()["sent"] >= 1
    mine = [c for c in calls if str(c.url) == ep]
    assert mine and mine[-1].headers["content-encoding"] == "aes128gcm" and mine[-1].headers["authorization"].startswith("vapid t=")
    assert f"k={push.keys()[0]}" in mine[-1].headers["authorization"]  # type: ignore[index]
    assert len(mine[-1].content) > 86 + 16
    # 500 은 푸시 서비스의 일시 장애라 실패 횟수도 삭제도 없다(A-07). 403 은 요청이 거절된 것이라 횟수 +1(부르는 횟수를 줄이려 3에서 시작)
    status["code"] = 500
    _db("update app.push_subscriptions set fail_count = 3 where endpoint = %s", (ep,))
    duty.post("/api/v1/push/test")
    assert _db("select fail_count from app.push_subscriptions where endpoint = %s", (ep,)) == [(3,)]
    status["code"] = 403
    duty.post("/api/v1/push/test")
    assert _db("select fail_count from app.push_subscriptions where endpoint = %s", (ep,)) == [(4,)]
    # 410·404 → 바로 삭제, 403 다섯 번째 → 삭제(한 번 부를 때 세 기기)
    ep2, ep3 = _fake_endpoint(), _fake_endpoint()
    endpoints.extend([ep2, ep3])
    assert duty.post("/api/v1/push/subscriptions", json={"endpoint": ep2, "keys": _sub_keys()}).status_code == 204
    assert duty.post("/api/v1/push/subscriptions", json={"endpoint": ep3, "keys": _sub_keys()}).status_code == 204
    status[ep2], status[ep3] = 410, 404
    duty.post("/api/v1/push/test")
    assert _db("select endpoint from app.push_subscriptions where endpoint = any(%s)", ([ep, ep2, ep3],)) == []
    # 끄기(DELETE): 없으면 그대로 204
    ep4 = _fake_endpoint()
    endpoints.append(ep4)
    duty.post("/api/v1/push/subscriptions", json={"endpoint": ep4, "keys": _sub_keys()})
    assert _delete(duty, "/api/v1/push/subscriptions", {"endpoint": ep4}).status_code == 204
    assert _db("select 1 from app.push_subscriptions where endpoint = %s", (ep4,)) == []
    assert _delete(duty, "/api/v1/push/subscriptions", {"endpoint": ep4}).status_code == 204

    # 스위치 끔 → 보내지 않음
    async def off(key, default=None):
        return {"enabled": False} if key == "push" else default

    ep5 = _fake_endpoint()
    endpoints.append(ep5)
    merchant.post("/api/v1/push/subscriptions", json={"endpoint": ep5, "keys": _sub_keys()})
    monkeypatch.setattr(push.appsettings, "get", off)
    n0 = len(calls)
    r = merchant.post("/api/v1/push/test")
    assert r.status_code == 200 and r.json()["sent"] == 0 and len(calls) == n0


@needs_db
def test_new_report_pushes_store_device_immediately(client, merchant, endpoints, mock_push, created_reports):
    calls, _ = mock_push
    ep = _fake_endpoint()
    endpoints.append(ep)
    assert merchant.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()}).status_code == 204
    r = post_report(client, "SS-2", "가게 앞에서 음악 소리가 커요 푸시시험")
    assert r.status_code == 201
    code = r.json()["public_code"]
    created_reports.append(code)
    hit = [c for c in calls if str(c.url) == ep]
    assert len(hit) == 1 and hit[0].headers["urgency"] in ("normal", "high")
    st = _db("select n.push_state from app.notifications n join app.reports r on r.id = n.report_id join app.profiles p on p.store_id = n.target_store_id"
             " where r.public_code = %s and p.role = 'merchant' and p.store_id is not null limit 1", (code,))
    assert st and st[0][0] == "done"
    # 같은 알림을 cron 이 다시 돌려도 한 번만(선점 후 done).
    # 순서 의존 수정: 이전에 돈 다른 시험이 남긴 '아직 안 보낸' 알림(같은 가게 앞)이 이 기기로 가는 것은 이 시험과 무관하다.
    # 그래서 '보낸 요청 수'가 아니라 이 신고의 알림 행이 바뀌지 않았는지(이미 done, 보낸 시각 그대로)로 본다.
    own = ("select n.id, n.push_state, n.pushed_at from app.notifications n join app.reports r on r.id = n.report_id where r.public_code = %s order by n.id")
    before = _db(own, (code,))
    assert before and all(row[1] is not None for row in before)  # 접수 직후 push_now 가 이 신고의 알림을 모두 처리했다
    out = client.portal.call(push.dispatch)
    assert out["enabled"] is True
    assert _db(own, (code,)) == before  # 이 신고의 알림은 다시 잡히지 않는다(다른 시험이 남긴 알림만 처리될 수 있다)


@needs_db
def test_resident_push_token_and_open_path(client, duty, mock_push, created_reports):
    calls, _ = mock_push
    r = post_report(client, "SS-2", "골목에 쓰레기가 쌓였어요 주민푸시시험")
    assert r.status_code == 201
    b = r.json()
    created_reports.append(b["public_code"])
    code, tok = b["public_code"], b["status_token"]
    ep = _fake_endpoint()
    body = {"endpoint": ep, "keys": _sub_keys(), "open_path": f"/s/{code}?t={tok}"}
    try:
        bad = client.post(f"/api/v1/public/reports/{code}/push?t={'0' * 32}", json=body)
        assert bad.status_code == 404
        validate_response("addReportPush", 404, bad.json())
        assert client.post(f"/api/v1/public/reports/{code}/push", json=body).status_code == 404  # 토큰 없음
        evil = {**body, "open_path": "https://evil.example.com/"}
        assert client.post(f"/api/v1/public/reports/{code}/push?t={tok}", json=evil).status_code == 422
        assert client.post(f"/api/v1/public/reports/{code}/push?t={tok}", json={**body, "endpoint": "https://evil.example.com/p"}).status_code == 422
        ok = client.post(f"/api/v1/public/reports/{code}/push?t={tok}", json=body)
        assert ok.status_code == 204
        assert _db("select open_path from app.push_subscriptions where endpoint = %s", (ep,)) == [(f"/s/{code}?t={tok}",)]
        # 진행 안내 승인 → 주민 기기에 '회신이 왔어요' 한 번, 같은 종류 두 번째는 안 보냄
        rid = _db("select id from app.reports where public_code = %s", (code,))[0][0]
        for _ in range(2):
            rr = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": "민원을 확인했고 가게에 안내하고 있습니다.", "kind": "progress"})
            assert rr.status_code == 200
        assert len([c for c in calls if str(c.url) == ep]) == 1
        assert _db("select kind, push_state from app.resident_pushes where report_id = %s", (rid,)) == [("progress", "done")]
        gone = client.request("DELETE", f"/api/v1/public/reports/{code}/push?t={tok}", json={"endpoint": ep})
        assert gone.status_code == 204
        assert _db("select 1 from app.push_subscriptions where endpoint = %s", (ep,)) == []
        assert client.request("DELETE", f"/api/v1/public/reports/{code}/push?t={'1' * 32}", json={"endpoint": ep}).status_code == 404
    finally:
        _db("delete from app.push_subscriptions where endpoint = %s", (ep,))


@needs_db
def test_duty_now_and_roster_put_far_future(client, duty, ops, merchant, gu):
    r = duty.get("/api/v1/duty/now")
    assert r.status_code == 200
    validate_response("getDutyNow", 200, r.json())
    assert merchant.get("/api/v1/duty/now").status_code == 200
    me = {x["area_id"]: x for x in r.json()["items"]}
    assert me["seongsu-cafe"]["roster_used"] is True and me["sadang"]["roster_used"] is False

    # 3주 뒤 한 주(이번 주 칸은 건드리지 않는다)
    start = (datetime.now(KST) + timedelta(days=21)).replace(hour=12, minute=0, second=0, microsecond=0)
    frm, to = start, start + timedelta(days=7)
    q = {"area_id": "seongsu-cafe", "from": frm.isoformat(), "to": to.isoformat()}
    r = ops.get("/api/v1/duty/roster", params=q)
    assert r.status_code == 200
    validate_response("getDutyRoster", 200, r.json())
    assert r.json()["items"] == []
    people = {p["display_name"]: p["user_id"] for p in r.json()["people"]}
    assert len(people) >= 3
    a, b = list(people.values())[:2]
    s1 = (frm + timedelta(hours=6)).isoformat(), (frm + timedelta(hours=10)).isoformat()
    s2 = (frm + timedelta(hours=10)).isoformat(), (frm + timedelta(hours=14)).isoformat()
    put = {"area_id": "seongsu-cafe", "from": frm.isoformat(), "to": to.isoformat(),
           "shifts": [{"starts_at": s1[0], "ends_at": s1[1], "user_id": a, "backup_user_id": b}, {"starts_at": s2[0], "ends_at": s2[1], "user_id": b}]}
    try:
        def put_as(who, body):
            return who.client.put("/api/v1/duty/roster", json=body, headers=who._h({}))

        assert put_as(duty, put).status_code == 403
        assert put_as(gu, put).status_code == 403
        r = put_as(ops, put)
        assert r.status_code == 200, r.text
        validate_response("putDutyRoster", 200, r.json())
        assert [x["user_id"] for x in r.json()["items"]] == [a, b] and r.json()["items"][0]["backup_user_id"] == b
        # 겹침·길이·사람·기간 검사 → 422
        overlap = {**put, "shifts": [put["shifts"][0], {"starts_at": (frm + timedelta(hours=9)).isoformat(), "ends_at": s2[1], "user_id": b}]}
        short = {**put, "shifts": [{"starts_at": s1[0], "ends_at": (frm + timedelta(hours=6, minutes=10)).isoformat(), "user_id": a}]}
        long_ = {**put, "shifts": [{"starts_at": s1[0], "ends_at": (frm + timedelta(hours=31)).isoformat(), "user_id": a}]}
        ops_id = _db("select user_id::text from app.profiles where role = 'ops' limit 1")[0][0]
        not_duty = {**put, "shifts": [{"starts_at": s1[0], "ends_at": s1[1], "user_id": ops_id}]}
        same = {**put, "shifts": [{"starts_at": s1[0], "ends_at": s1[1], "user_id": a, "backup_user_id": a}]}
        outside = {**put, "shifts": [{"starts_at": (frm - timedelta(hours=1)).isoformat(), "ends_at": s1[1], "user_id": a}]}
        too_wide = {**put, "to": (frm + timedelta(days=9)).isoformat()}
        for bad in (overlap, short, long_, not_duty, same, outside, too_wide):
            rr = put_as(ops, bad)
            assert rr.status_code == 422, bad
            validate_response("putDutyRoster", 422, rr.json())
        assert len(ops.get("/api/v1/duty/roster", params=q).json()["items"]) == 2  # 실패한 PUT 은 아무것도 안 바꿈
        assert ops.get("/api/v1/duty/roster", params={**q, "to": frm.isoformat()}).status_code == 422
        assert ops.get("/api/v1/duty/roster", params={**q, "area_id": "nowhere"}).status_code == 422
        assert merchant.get("/api/v1/duty/roster", params=q).status_code == 403
        audit = _db("select reason, before_n, after_n from app.roster_changes where area_id = 'seongsu-cafe' and from_at = %s order by id", (frm,))
        assert audit[0] == ("put", 0, 2)
    finally:
        r = ops.client.put("/api/v1/duty/roster", json={**put, "shifts": []}, headers=ops._h({}))
        assert r.status_code == 200 and r.json()["items"] == []
        _db("delete from app.roster_changes where area_id = 'seongsu-cafe' and from_at = %s and to_at = %s", (frm, to))


@needs_db
def test_ops_brief_has_no_report_text(client, ops, gu, merchant, duty, created_reports):
    marker = "브리프비밀" + secrets.token_hex(3)
    r = post_report(client, "SS-2", f"가게 앞 소음이 심해요 {marker}")
    assert r.status_code == 201
    created_reports.append(r.json()["public_code"])
    for who in (ops, gu):
        b = who.get("/api/v1/ops/brief")
        assert b.status_code == 200
        validate_response("getOpsBrief", 200, b.json())
        t = b.json()["text"]
        assert len(t) <= 600 and t.startswith("달빛신호등 운영 현황 · ") and "민원 " in t and "지금 상생지원단 · " in t and b.json()["url"].endswith("/ops")
        assert marker not in t and "010" not in t and r.json()["public_code"] not in t
    one = ops.get("/api/v1/ops/brief", params={"area_id": "seongsu-cafe"})
    assert one.status_code == 200 and "성수카페거리" in one.json()["text"]
    assert ops.get("/api/v1/ops/brief", params={"area_id": "nowhere"}).status_code == 422
    assert merchant.get("/api/v1/ops/brief").status_code == 403
    assert duty.get("/api/v1/ops/brief").status_code == 403


@needs_db
def test_notifications_list_has_new_fields(client, ops, duty):
    for who in (ops, duty):
        r = who.get("/api/v1/notifications")
        assert r.status_code == 200
        validate_response("listNotifications", 200, r.json())
        for it in r.json()["items"]:
            assert {"area_id", "count", "starts_at"} <= set(it)


@needs_db
def test_internal_dispatch_needs_secret(client):
    assert client.post("/api/internal/push/dispatch").status_code == 401


@needs_db
def test_demo_reset_roster_makes_stage_phone_current_duty(client):
    """시연 초기화의 근무 칸 다시 만들기(롤백): 성수·건대 정시 4시간 칸: 지금 성수=무대 휴대폰 당번(주), 건대=duty2(예비). 겹침 없음."""
    from app.routers.demo import rebuild_demo_roster

    async def run() -> dict:
        async with await psycopg.AsyncConnection.connect(session_dsn(), row_factory=psycopg.rows.dict_row) as c:
            try:
                n = await rebuild_demo_roster(c, None)
                cur = await c.execute(
                    "select area_id, user_id::text as u, backup_user_id::text as b, starts_at, ends_at from app.duty_roster"
                    " where area_id = any(%s) and starts_at <= now() and ends_at > now()", (["seongsu-cafe", "kondae"],),
                )
                now_rows = await cur.fetchall()
                cur = await c.execute(
                    "select count(*)::int as n from app.duty_roster a join app.duty_roster b on a.area_id = b.area_id and a.id < b.id"
                    " and a.starts_at < b.ends_at and b.starts_at < a.ends_at where a.area_id = any(%s)", (["seongsu-cafe", "kondae"],),
                )
                overlaps = (await cur.fetchone())["n"]  # type: ignore[index]
                cur = await c.execute("select value from app.settings where key = 'demo_duty'")
                dd = (await cur.fetchone())["value"]  # type: ignore[index]
                return {"n": n, "rows": now_rows, "overlaps": overlaps, "dd": dd}
            finally:
                await c.rollback()

    out = client.portal.call(run)
    assert out["n"] == 2 and out["overlaps"] == 0
    by = {r["area_id"]: r for r in out["rows"]}
    assert sorted(by) == ["kondae", "seongsu-cafe"]
    # 무대 휴대폰(주)이 지금 성수 당번, 예비 당번이 지금 건대 당번 — 두 상권이 같은 사람 복사본이 아니다
    assert by["seongsu-cafe"]["u"] == out["dd"]["primary"] and by["seongsu-cafe"]["b"] == out["dd"]["backup"]
    assert by["kondae"]["u"] == out["dd"]["backup"] and by["kondae"]["u"] != by["seongsu-cafe"]["u"]
    for r in out["rows"]:
        assert r["ends_at"] - r["starts_at"] == timedelta(hours=4)  # 정시 4시간 칸
        assert r["starts_at"].astimezone(KST).hour in (2, 6, 10, 14, 18, 22) and r["starts_at"].minute == 0


def test_test_payload_opens_role_home():
    from app.domain.push.service import test_payload
    assert test_payload("ops")["url"] == "/ops"
    assert test_payload("gu")["url"] == "/ops"
    assert test_payload("duty")["url"] == "/m"
    assert test_payload("merchant")["url"] == "/m"


# ---- 2차 보완 core: L36(endpoint 가로채기)·P2(sending 에 굳은 행) ---------------------------
@needs_db
def test_push_endpoint_takeover_rejected(duty, merchant, endpoints):
    ep = _fake_endpoint()
    endpoints.append(ep)
    assert duty.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()}).status_code == 204
    k2 = _sub_keys()
    r = merchant.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": k2})
    assert r.status_code == 409
    validate_response("addPushSubscription", 409, r.json())
    row = _db("select p.role::text, s.p256dh from app.push_subscriptions s join app.profiles p on p.user_id = s.user_id where s.endpoint = %s", (ep,))
    assert row[0][0] == "duty" and row[0][1] != k2["p256dh"]  # 주인도 키도 그대로
    # 로그아웃으로 이전 계정이 구독을 지운 뒤에는 다른 계정이 등록할 수 있다
    assert _delete(duty, "/api/v1/push/subscriptions", {"endpoint": ep}).status_code == 204
    assert merchant.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": k2}).status_code == 204
    assert _db("select p.role::text from app.push_subscriptions s join app.profiles p on p.user_id = s.user_id where s.endpoint = %s", (ep,)) == [("merchant",)]


@needs_db
def test_same_user_resubscribe_ok(duty, endpoints):
    ep = _fake_endpoint()
    endpoints.append(ep)
    assert duty.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()}).status_code == 204
    k2 = _sub_keys()
    assert duty.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": k2}).status_code == 204
    assert _db("select p256dh from app.push_subscriptions where endpoint = %s", (ep,)) == [(k2["p256dh"],)]


@needs_db
def test_push_endpoint_of_deactivated_owner_can_be_taken(duty, merchant, endpoints):
    ep = _fake_endpoint()
    endpoints.append(ep)
    assert duty.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()}).status_code == 204
    uid = _db("select user_id::text from app.push_subscriptions where endpoint = %s", (ep,))[0][0]
    _db("update app.profiles set active = false where user_id = %s", (uid,))
    try:
        assert merchant.post("/api/v1/push/subscriptions", json={"endpoint": ep, "keys": _sub_keys()}).status_code == 204
    finally:
        _db("update app.profiles set active = true where user_id = %s", (uid,))


@needs_db
def test_stuck_sending_rows_reclaimed(conn):
    """선점 뒤 프로세스가 죽어 'sending' 에 굳은 행은 10분 뒤 다시 집힌다. 방금 선점한 행은 그대로 둔다(중복 발송 방지)."""
    rid = _report(conn, "KD-2", datetime.now(KST), is_test=True)
    ids = {}
    for tag, at, kind in (("fresh", "now() - interval '1 minute'", "ack_overdue"), ("stuck", "now() - interval '15 minutes'", "action_overdue"), ("legacy", "null", "escalated")):  # legacy: 선점 시각이 없는 예전 굳은 행
        nid = _notif(conn, rid, kind, "duty")
        conn.execute(f"update app.notifications set push_state = 'sending', pushed_at = {at}, created_at = now() - interval '12 minutes' where id = %s", (nid,))
        ids[tag] = nid
    got = {int(r[0]) for r in conn.execute(push.CLAIM_N, {"stale": push.STALE_MIN, "reclaim": push.RECLAIM_MIN, "rids": [rid], "lim": 50}).fetchall()}
    assert ids["stuck"] in got and ids["legacy"] in got and ids["fresh"] not in got
    # 집은 행은 선점 시각이 새로 찍혀 바로 다시 집히지 않는다
    again = {int(r[0]) for r in conn.execute(push.CLAIM_N, {"stale": push.STALE_MIN, "reclaim": push.RECLAIM_MIN, "rids": [rid], "lim": 50}).fetchall()}
    assert not (again & got)


@needs_db
def test_stuck_resident_sending_rows_reclaimed(conn):
    rid = _report(conn, "KD-2", datetime.now(KST), is_test=True)
    conn.execute("insert into app.resident_pushes (report_id, kind, push_state, pushed_at) values (%s, 'final', 'sending', now() - interval '15 minutes')", (rid,))
    conn.execute("insert into app.resident_pushes (report_id, kind, push_state, pushed_at) values (%s, 'progress', 'sending', now())", (rid,))
    got = conn.execute(push.CLAIM_R, {"stale": push.STALE_MIN, "reclaim": push.RECLAIM_MIN, "rids": [rid], "lim": 50}).fetchall()
    kinds = {r[0] for r in conn.execute("select kind from app.resident_pushes where id = any(%s)", ([int(r[0]) for r in got],)).fetchall()}
    assert kinds == {"final"}


# ---- M6 ---------------------------------------------------------------------------
def test_bad_endpoint_does_not_abort_batch(monkeypatch):
    good, bad = _fake_endpoint(), _fake_endpoint()

    def handler(req: httpx.Request) -> httpx.Response:
        if str(req.url) == bad:
            raise httpx.InvalidURL("rejected by httpx")
        return httpx.Response(201)

    monkeypatch.setattr(push, "TRANSPORT", httpx.MockTransport(handler))
    pl = {"title": "t", "body": "b", "tag": "x", "url": "/"}
    msgs = [{"sid": i, "endpoint": ep, **_sub_keys(), "payload": pl, "urgency": "normal", "ttl": 60} for i, ep in ((1, good), (2, bad))]
    out = asyncio.run(push.send_messages(msgs, push.keys() or ("a", "b", "c")))
    assert out == {1: "ok", 2: "gone"}


def test_value_error_from_client_is_gone(monkeypatch):
    ep = _fake_endpoint()

    def handler(req: httpx.Request) -> httpx.Response:
        raise ValueError("bad header")

    monkeypatch.setattr(push, "TRANSPORT", httpx.MockTransport(handler))
    pl = {"title": "t", "body": "b", "tag": "x", "url": "/"}
    out = asyncio.run(push.send_messages([{"sid": 1, "endpoint": ep, **_sub_keys(), "payload": pl, "urgency": "normal", "ttl": 60}], push.keys() or ("a", "b", "c")))
    assert out == {1: "gone"}
