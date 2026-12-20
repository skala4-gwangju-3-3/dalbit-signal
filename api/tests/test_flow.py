"""통합 시험(실제 Supabase, 시험이 만든 신고는 끝에 is_test+보관 처리): 신고 접수 → 열람 → 조치 → 회신, 권한, 계약 일치."""
from __future__ import annotations

import json
import os
import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.http import sign_did
from app.domain.demo import synthetic
from app.main import app
from tests.conftest import needs_db, prod_reset, session_dsn
from tests.contract import validate_response

pytestmark = needs_db
CSRF = {"X-Requested-With": "dalbit-web"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


class As:
    """한 TestClient(한 이벤트 루프)를 쓰면서 역할별 세션 쿠키를 요청마다 붙인다."""

    def __init__(self, client: TestClient, cookie: str):
        self.client, self.cookie = client, cookie

    def _h(self, kw: dict) -> dict:
        h = dict(kw.pop("headers", None) or {})
        h.update(CSRF)
        h["Cookie"] = f"dalbit_session={self.cookie}"
        return h

    def get(self, url: str, **kw):
        h = self._h(kw)
        return self.client.get(url, headers=h, **kw)

    def post(self, url: str, **kw):
        h = self._h(kw)
        return self.client.post(url, headers=h, **kw)

    @property
    def cookies(self):
        return {"dalbit_session": self.cookie}


def _login(client_: TestClient, key: str) -> As:
    r = client_.post(
        "/api/v1/auth/login",
        json={"email": os.environ[f"DEMO_EMAIL_{key}"], "password": os.environ[f"DEMO_PASSWORD_{key}"]},
        headers=CSRF,
    )
    assert r.status_code == 200, r.text
    validate_response("login", 200, r.json())
    cookie = client_.cookies.get("dalbit_session")
    assert cookie
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
    client_.cookies.clear()
    return As(client_, cookie)


@pytest.fixture(scope="module")
def merchant(client):
    return _login(client, "merchant1")


@pytest.fixture(scope="module")
def duty(client):
    return _login(client, "duty")


@pytest.fixture(scope="module")
def ops(client):
    return _login(client, "ops")


@pytest.fixture(scope="module")
def gu(client):
    return _login(client, "gu")


def qr(zone_id: str) -> str:
    with psycopg.connect(session_dsn()) as conn:
        return conn.execute("select qr_token from app.zones where id = %s", (zone_id,)).fetchone()[0]  # type: ignore[index]


def post_report(client: TestClient, zone: str, text: str, key: str | None = None, lang: str = "ko"):
    return client.post(
        "/api/v1/public/reports",
        json={"qr_token": qr(zone), "text": text, "lang": lang},
        headers={"Idempotency-Key": key or str(uuid.uuid4())},
    )


def test_public_endpoints_match_contract(client):
    r = client.get("/api/health")
    assert r.status_code in (200, 503)
    validate_response("getHealth", r.status_code, r.json())
    r = client.get("/api/v1/public/config")
    assert r.status_code == 200 and "max-age=30" in r.headers["cache-control"]
    validate_response("getPublicConfig", 200, r.json())
    r = client.get(f"/api/v1/public/zones/{qr('SS-2')}")
    assert r.status_code == 200
    validate_response("getPublicZone", 200, r.json())
    r = client.get("/api/v1/public/zones/not-a-real-token-xx")
    assert r.status_code == 404 and r.json()["code"] == "INVALID_QR"
    validate_response("getPublicZone", 404, r.json())
    r = client.get("/api/v1/public/data-sources")
    assert r.status_code == 200
    validate_response("getDataSources", 200, r.json())


def test_create_report_validation(client):
    r = post_report(client, "SS-2", "")
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_FAILED"
    validate_response("createReport", 422, r.json())
    r = post_report(client, "SS-2", "가" * 501)
    assert r.status_code == 422
    r = client.post("/api/v1/public/reports", json={"qr_token": qr("SS-2"), "text": "x", "lang": "ko"})
    assert r.status_code == 422  # Idempotency-Key 없음
    r = client.post("/api/v1/public/reports", json={"qr_token": "zzzzzzzzzzzz", "text": "음악이 시끄러워요", "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 404 and r.json()["code"] == "INVALID_QR"
    r = client.post("/api/v1/public/reports", json={"qr_token": qr("SS-2"), "text": "음", "lang": "fr", "x": 1}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 422


def test_report_flow_and_privacy(client, created_reports):
    key = str(uuid.uuid4())
    text = "가게 앞 음악 소리가 너무 커요. 제 번호는 010-1234-5678 입니다"
    r = post_report(client, "SS-2", text, key)
    assert r.status_code == 201, r.text
    validate_response("createReport", 201, r.json())
    code, tok = r.json()["public_code"], r.json()["status_token"]
    created_reports.append(code)
    assert r.headers["cache-control"] == "no-store"
    # 같은 키·같은 본문 → 200, 같은 접수번호
    r2 = post_report(client, "SS-2", text, key)
    assert r2.status_code == 200 and r2.json()["public_code"] == code and r2.json()["status_token"] == tok
    validate_response("createReport", 200, r2.json())
    # 같은 키·다른 본문 → 409
    r3 = post_report(client, "SS-2", "다른 내용입니다", key)
    assert r3.status_code == 409 and r3.json()["code"] == "IDEMPOTENCY_MISMATCH"
    validate_response("createReport", 409, r3.json())
    # 원문이 DB 어디에도 없다
    with psycopg.connect(session_dsn()) as conn:
        row = conn.execute("select text_masked, status::text, cardinality(store_ids), category::text from app.reports where public_code = %s", (code,)).fetchone()
        assert row is not None
        assert "1234" not in row[0] and "010" not in row[0] and "[전화번호]" in row[0]
        assert row[1] == "assigned" and row[2] == 3
        n = conn.execute("select count(*) from app.reports where public_code = %s", (code,)).fetchone()[0]  # type: ignore[index]
        assert n == 1
        events = [x[0] for x in conn.execute("select type from app.report_events e join app.reports r on r.id = e.report_id where r.public_code = %s order by e.id", (code,))]
        assert events[:3] == ["received", "rule_classified", "assigned"]
    # 내 신고 조회
    s = client.get(f"/api/v1/public/reports/{code}", params={"t": tok})
    assert s.status_code == 200
    validate_response("getPublicReport", 200, s.json())
    assert s.json()["step"] == "received" and s.json()["reply"] is None
    assert "text_masked" not in s.json()
    etag = s.headers["etag"]
    s304 = client.get(f"/api/v1/public/reports/{code}", params={"t": tok}, headers={"If-None-Match": etag})
    assert s304.status_code == 304
    # 토큰이 틀리면 없는 번호와 똑같이 404
    bad = client.get(f"/api/v1/public/reports/{code}", params={"t": "0" * 32})
    none = client.get("/api/v1/public/reports/SS2-ZZZZ", params={"t": "0" * 32})
    assert bad.status_code == none.status_code == 404
    assert {k: v for k, v in bad.json().items() if k != "request_id"} == {k: v for k, v in none.json().items() if k != "request_id"}
    validate_response("getPublicReport", 404, bad.json())
    # classify(AI 실패해도 204), 두 번 불러도 204
    c1 = client.post(f"/api/v1/public/reports/{code}/classify", params={"t": tok})
    c2 = client.post(f"/api/v1/public/reports/{code}/classify", params={"t": tok})
    assert c1.status_code == 204 and c2.status_code == 204
    # 회신 전에는 만족도 409
    f = client.post(f"/api/v1/public/reports/{code}/feedback", params={"t": tok}, json={"score": 5})
    assert f.status_code == 409
    validate_response("sendFeedback", 409, f.json())


def test_emergency_notice_and_pii_kinds(client, created_reports):
    r = post_report(client, "KD-1", "지금 사람들이 크게 싸우고 있어요 칼을 든 사람도 있어요")
    assert r.status_code == 201
    created_reports.append(r.json()["public_code"])
    assert r.json()["emergency_notice"] is True


def test_list_reports_poll_interval_follows_role(client, merchant, duty, ops, gu):
    """ops·gu는 ops_ms, merchant·duty는 staff_ms(공개 설정의 poll과 같은 값)."""
    poll = client.get("/api/v1/public/config").json()["poll"]
    got = {n: who.get("/api/v1/reports", params={"limit": 1}).json()["poll_after_ms"] for n, who in (("merchant", merchant), ("duty", duty), ("ops", ops), ("gu", gu))}
    assert got == {"merchant": poll["staff_ms"], "duty": poll["staff_ms"], "ops": poll["ops_ms"], "gu": poll["ops_ms"]}
    assert poll["ops_ms"] != poll["staff_ms"]


def test_staff_flow_roles_and_replies(client, merchant, duty, ops, gu, created_reports):
    r = post_report(client, "SS-2", "골목에 쓰레기가 쌓여서 냄새가 심해요")
    code, tok = r.json()["public_code"], r.json()["status_token"]
    created_reports.append(code)
    other = post_report(client, "KD-1", "입간판이 길을 막고 있어요")
    created_reports.append(other.json()["public_code"])
    # 목록: 가게는 자기 구역 건만
    lst = merchant.get("/api/v1/reports", params={"limit": 200})
    assert lst.status_code == 200
    validate_response("listReports", 200, lst.json())
    codes = {i["public_code"] for i in lst.json()["items"]}
    assert code in codes and other.json()["public_code"] not in codes
    rid = next(i["id"] for i in lst.json()["items"] if i["public_code"] == code)
    other_id = next(i["id"] for i in duty.get("/api/v1/reports", params={"limit": 200}).json()["items"] if i["public_code"] == other.json()["public_code"])
    # 가게 A가 남의 신고 → 403
    forbidden = merchant.post(f"/api/v1/reports/{other_id}/ack")
    assert forbidden.status_code == 403
    validate_response("ackReport", 403, forbidden.json())
    assert merchant.get(f"/api/v1/reports/{other_id}").status_code == 403
    # 자치구는 읽기만
    assert gu.get("/api/v1/reports").status_code == 200
    assert gu.post(f"/api/v1/reports/{rid}/ack").status_code == 403
    # 열람 전 조치 → 409
    early = merchant.post(f"/api/v1/reports/{rid}/resolve", json={"code": "cleaned"})
    assert early.status_code == 409
    validate_response("resolveReport", 409, early.json())
    # 열람
    a = merchant.post(f"/api/v1/reports/{rid}/ack")
    assert a.status_code == 200, a.text
    validate_response("ackReport", 200, a.json())
    assert a.json()["status"] == "acked" and a.json()["undo_until"]
    again = merchant.post(f"/api/v1/reports/{rid}/ack")
    assert again.status_code == 409
    # 되돌리기(10초 안)
    ev = [e for e in a.json()["events"] if e["type"] == "acked"][-1]["id"]
    u = merchant.post(f"/api/v1/reports/{rid}/undo", json={"event_id": ev})
    assert u.status_code == 200 and u.json()["status"] == "assigned"
    validate_response("undoReportAction", 200, u.json())
    assert merchant.post(f"/api/v1/reports/{rid}/ack").status_code == 200
    # 조치
    res = merchant.post(f"/api/v1/reports/{rid}/resolve", json={"code": "cleaned", "memo": "수거했어요"})
    assert res.status_code == 200 and res.json()["status"] == "resolved"
    validate_response("resolveReport", 200, res.json())
    # 가게는 회신 불가(403), 당번은 가능
    assert merchant.post(f"/api/v1/reports/{rid}/reply", json={"text": "처리했습니다 감사합니다", "kind": "final"}).status_code == 403
    # 검사에 걸리는 회신 → 422 REPLY_REJECTED + fields
    bad = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": "처리했어요. 문의는 010-1234-5678로 주세요", "kind": "final"})
    assert bad.status_code == 422 and bad.json()["code"] == "REPLY_REJECTED"
    assert {"field": "text", "reason": "contains_phone"} in bad.json()["fields"]
    validate_response("approveReply", 422, bad.json())
    # 승인 전 신고자 화면에는 회신이 없다
    assert client.get(f"/api/v1/public/reports/{code}", params={"t": tok}).json()["reply"] is None
    ok = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": "민원을 내 주셔서 고맙습니다. 쓰레기를 수거했습니다.", "kind": "final"})
    assert ok.status_code == 200, ok.text
    validate_response("approveReply", 200, ok.json())
    assert ok.json()["status"] == "replied"
    pub = client.get(f"/api/v1/public/reports/{code}", params={"t": tok})
    validate_response("getPublicReport", 200, pub.json())
    assert pub.json()["reply"]["text"].startswith("민원을 내 주셔서") and pub.json()["step"] == "replied" and pub.json()["poll_after_ms"] == 0
    # 만족도 한 번만
    f = client.post(f"/api/v1/public/reports/{code}/feedback", params={"t": tok}, json={"score": 5})
    assert f.status_code == 204
    assert client.post(f"/api/v1/public/reports/{code}/feedback", params={"t": tok}, json={"score": 4}).status_code == 409
    # 상세·알림·지표·권한
    d = duty.get(f"/api/v1/reports/{rid}")
    validate_response("getReport", 200, d.json())
    n = duty.get("/api/v1/notifications")
    validate_response("listNotifications", 200, n.json())
    m = duty.get("/api/v1/metrics/summary")
    assert m.status_code == 200
    validate_response("getMetricsSummary", 200, m.json())
    assert merchant.get("/api/v1/metrics/summary").status_code == 403
    assert duty.get("/api/v1/ops/status").status_code == 403
    o = ops.get("/api/v1/ops/status")
    assert o.status_code == 200
    validate_response("getOpsStatus", 200, o.json())
    me = merchant.get("/api/v1/me")
    validate_response("getMe", 200, me.json())
    assert me.json()["role"] == "merchant" and me.json()["store_id"]


def test_auth_required_and_csrf(client):
    r = client.get("/api/v1/reports")
    assert r.status_code == 401
    validate_response("listReports", 401, r.json())
    r = client.get("/api/v1/me")
    assert r.status_code == 401


def test_cookie_post_needs_csrf_header(client, ops):
    r = client.post("/api/v1/notifications/1/read", headers={"Cookie": f"dalbit_session={ops.cookie}"})  # X-Requested-With 없음
    assert r.status_code == 403


def test_login_wrong_password_401_without_leak(client):
    r = client.post("/api/v1/auth/login", json={"email": "nobody@dalbit-signal.vercel.app", "password": "wrong-password-123"})
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHENTICATED"
    validate_response("login", 401, r.json())
    assert "set-cookie" not in r.headers


def test_login_lock_is_per_email_not_whole_ip(client):
    """같은 이메일 5번 실패 → 6번째 429. 같은 IP의 다른 이메일은 잠기지 않는다(IP 한도는 50).
    행사장처럼 한 IP를 여럿이 쓸 때 남의 실패로 다른 기기까지 잠기지 않아야 한다."""
    a = f"lock-a-{uuid.uuid4().hex[:8]}@example.com"
    b = f"lock-b-{uuid.uuid4().hex[:8]}@example.com"
    try:
        codes = [client.post("/api/v1/auth/login", json={"email": a, "password": "wrong-password-123"}).status_code for _ in range(6)]
        assert codes[:5] == [401] * 5 and codes[5] == 429, codes
        r = client.post("/api/v1/auth/login", json={"email": b, "password": "wrong-password-123"})
        assert r.status_code == 401, r.text
    finally:
        with psycopg.connect(session_dsn()) as conn:
            conn.execute("delete from app.rate_limits where key like 'login:%%'")
            conn.commit()


def test_demo_endpoints_hidden_from_non_ops(duty, merchant, client):
    assert client.post("/api/v1/demo/reset").status_code == 404
    assert duty.post("/api/v1/demo/reset").status_code == 404
    assert merchant.post("/api/v1/demo/reset").status_code == 404


def test_report_rate_limit_429_with_retry_after(client, created_reports):
    """같은 기기(쿠키)로 10분에 한도를 넘기면 429 + Retry-After. 팀 기기는 제외."""
    did = "rl-test-" + uuid.uuid4().hex
    client.cookies.set("dalbit_did", sign_did(did))
    try:
        limit = None
        with psycopg.connect(session_dsn()) as conn:
            limit = conn.execute("select (value->(value->>'profile')->>'device_10m')::int from app.settings where key = 'rate_limit'").fetchone()[0]  # type: ignore[index]
        codes = []
        status = 0
        for _ in range(limit + 2):
            r = post_report(client, "KD-2", "시험 민원: 가게 앞 쓰레기")
            status = r.status_code
            if status == 201:
                codes.append(r.json()["public_code"])
            else:
                break
        created_reports.extend(codes)
        assert len(codes) == limit and status == 429
        assert r.json()["code"] == "RATE_LIMITED" and int(r.headers["retry-after"]) >= 1
        assert r.headers["ratelimit-limit"] == str(limit) and r.headers["ratelimit-remaining"] == "0"
        validate_response("createReport", 429, r.json())
    finally:
        client.cookies.clear()


def test_group_final_reply_is_progress_for_unresolved_members(client, duty, created_reports):
    """묶음 회신: 조치가 끝난 건만 최종 회신, 아직 열린 묶음 구성원에는 같은 글이 '진행 안내'로 달린다."""
    codes = []
    for t in ("시험 민원: 묶음 대표 골목 쓰레기", "시험 민원: 묶음 구성원 골목 쓰레기"):
        r = post_report(client, "KD-2", t)
        assert r.status_code == 201, r.text
        codes.append((r.json()["public_code"], r.json()["status_token"]))
        created_reports.append(r.json()["public_code"])
    items = {i["public_code"]: i["id"] for i in duty.get("/api/v1/reports?limit=200").json()["items"]}
    root, member = items[codes[0][0]], items[codes[1][0]]
    with psycopg.connect(session_dsn()) as conn:
        conn.execute("update app.reports set group_id = %s where id = %s", (root, member))
    assert duty.post(f"/api/v1/reports/{root}/ack").status_code == 200
    assert duty.post(f"/api/v1/reports/{root}/resolve", json={"code": "cleaned"}).status_code == 200
    r = duty.post(f"/api/v1/reports/{root}/reply", json={"text": "민원을 내 주셔서 고맙습니다. 골목을 정리했습니다.", "kind": "final"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "replied"
    m = duty.get(f"/api/v1/reports/{member}").json()
    assert m["status"] in ("received", "assigned") and m["replies"]["approved"][-1]["kind"] == "progress"
    assert [e["type"] for e in m["events"]][-1] == "progress_replied"
    s = client.get(f"/api/v1/public/reports/{codes[1][0]}?t={codes[1][1]}").json()
    assert s["reply"]["kind"] == "progress" and s["step"] != "replied" and s["feedback_allowed"] is False


def test_new_device_gets_cookie_on_first_report(client, created_reports):
    """구역 조회가 CDN 캐시 적중이면 Set-Cookie가 없다 → 쿠키 없이 온 첫 접수 201에 기기 쿠키를 심는다."""
    client.cookies.clear()
    r = post_report(client, "KD-2", "시험 민원: 새 기기 쿠키")
    assert r.status_code == 201, r.text
    created_reports.append(r.json()["public_code"])
    sc = r.headers.get("set-cookie", "").lower()
    assert "dalbit_did=" in sc and "httponly" in sc and "samesite=lax" in sc
    client.cookies.clear()


def test_feedback_limit_is_db_backed_and_progress_is_not_final(client, duty, created_reports):
    """진행 안내만 받은 신고: 4단계 '회신'·만족도는 아직(409). 만족도 POST 한도는 DB(기기 10분 10)."""
    r = post_report(client, "KD-2", "시험 민원: 진행 안내만 받은 민원")
    assert r.status_code == 201, r.text
    code, tok = r.json()["public_code"], r.json()["status_token"]
    created_reports.append(code)
    rid = duty.get("/api/v1/reports?limit=200").json()["items"]
    rid = next(i["id"] for i in rid if i["public_code"] == code)
    r = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": "민원을 확인했고 가게에 안내하고 있습니다.", "kind": "progress"})
    assert r.status_code == 200, r.text
    s = client.get(f"/api/v1/public/reports/{code}?t={tok}").json()
    validate_response("getPublicReport", 200, s)
    assert s["reply"]["kind"] == "progress" and s["step"] == "received" and s["steps"][3]["done_at"] is None and s["feedback_allowed"] is False
    did = "fb-test-" + uuid.uuid4().hex
    client.cookies.set("dalbit_did", sign_did(did))
    left = 600 - time.time() % 600  # app.rl_hit 은 고정 10분 창(:00·:10·…) → 11번이 창 경계를 넘으면 수가 0부터 다시 센다
    if left < 20:
        time.sleep(left + 1)
    try:
        codes = [client.post(f"/api/v1/public/reports/{code}/feedback?t={tok}", json={"score": 4}).status_code for _ in range(11)]
        assert codes[:10] == [409] * 10 and codes[10] == 429, codes
        with psycopg.connect(session_dsn()) as conn:
            n = conn.execute("select count(*) from app.rate_limits where key like 'feedback:%%' and count >= 10").fetchone()[0]  # type: ignore[index]
        assert n >= 1, "만족도 한도가 DB(app.rate_limits)에 남지 않았다"
    finally:
        client.cookies.clear()


@prod_reset
def test_demo_reset_repeated_codes_unique(ops):
    """초기화를 연달아 눌러도 500이 나지 않는다(예전: 시각 기반 시연 번호가 보관 건과 겹쳐 UniqueViolation)."""
    codes: set[str] = set()
    for _ in range(4):
        r = ops.post("/api/v1/demo/reset")
        assert r.status_code == 200, r.text
        ids = r.json()["demo_case_ids"]
        assert len(ids) == 3
        for i in ids:
            code = ops.get(f"/api/v1/reports/{i}").json()["public_code"]
            assert code.startswith("SS2-D") and code not in codes
            codes.add(code)


@prod_reset
def test_demo_reset_age_and_isolation(client, ops, created_reports):
    """시연 초기화(30초 안) → 시연 신고 3건 → 한 건만 +1441분 → 그 건만 자치구 인계 → 되돌리기."""
    r = ops.post("/api/v1/demo/reset")
    assert r.status_code == 200, r.text
    validate_response("demoReset", 200, r.json())
    body = r.json()
    assert body["took_ms"] < 30000 and len(body["demo_case_ids"]) == 3 and body["synthetic_count"] in (synthetic.total_count(False), synthetic.total_count(True))
    a, b, _awaiting = body["demo_case_ids"]
    # 시연 신고가 아닌 신고는 age 불가(409)
    plain = post_report(client, "SS-2", "시험 민원: 소음")
    created_reports.append(plain.json()["public_code"])
    plain_id = next(i["id"] for i in ops.get("/api/v1/reports", params={"limit": 200}).json()["items"] if i["public_code"] == plain.json()["public_code"])
    assert ops.post(f"/api/v1/demo/reports/{plain_id}/age", json={"minutes": 1441}).status_code == 409
    moved = ops.post(f"/api/v1/demo/reports/{a}/age", json={"minutes": 1441})
    assert moved.status_code == 200, moved.text
    validate_response("demoAgeReport", 200, moved.json())
    assert moved.json()["status"] == "escalated" and moved.json()["demo_shift_min"] == 1441
    other = ops.get(f"/api/v1/reports/{b}").json()
    assert other["status"] == "assigned" and other["demo_shift_min"] == 0
    back = ops.post(f"/api/v1/demo/reports/{a}/age", json={"minutes": 0})
    assert back.status_code == 200 and back.json()["status"] == "assigned" and back.json()["demo_shift_min"] == 0
    assert ops.post(f"/api/v1/demo/reports/{a}/age", json={"minutes": 7}).status_code == 422
    # 두 번째 초기화도 합성 신고 수는 그대로
    r2 = ops.post("/api/v1/demo/reset")
    assert r2.status_code == 200 and r2.json()["synthetic_count"] == body["synthetic_count"]
    # 팀 기기 등록
    d = ops.post("/api/v1/demo/device", json={"label": "시험 폰"})
    assert d.status_code == 200
    validate_response("demoRegisterDevice", 200, d.json())
    assert "dalbit_team" in d.headers["set-cookie"]


def test_sandbox_flow_is_isolated_and_gated(client, duty, created_reports):
    """셀프 체험: 스위치가 꺼져 있으면 404, 켜면 주민→가게→당번→회신이 한 토큰으로 돌고 본 목록·지표에는 안 섞인다."""
    from app.core import appsettings

    # 시험은 운영 DB를 쓴다. 운영에서 셀프 체험을 켜 두었을 수 있으므로 원래 값을 기억했다가 끝에 되돌린다.
    with psycopg.connect(session_dsn()) as conn:
        orig = conn.execute("select coalesce(value->'sandbox', 'false'::jsonb) from app.settings where key = 'features'").fetchone()[0]  # type: ignore[index]
        conn.execute("update app.settings set value = jsonb_set(value, '{sandbox}', 'false') where key = 'features'")
        conn.commit()
    appsettings.invalidate()
    try:
        assert client.post("/api/v1/demo/sandbox", json={"text": "체험", "lang": "ko"}).status_code == 404  # 꺼짐 → 404
        with psycopg.connect(session_dsn()) as conn:
            conn.execute("update app.settings set value = jsonb_set(value, '{sandbox}', 'true') where key = 'features'")
            conn.commit()
        appsettings.invalidate()
        before = duty.get("/api/v1/metrics/summary").json()["received"]
        r = client.post("/api/v1/demo/sandbox", json={"text": "체험: 골목에 쓰레기가 쌓여 있어요 010-1111-2222", "lang": "ko"})
        assert r.status_code == 201, r.text
        validate_response("sandboxStart", 201, r.json())
        st = r.json()
        sid, tok = st["sid"], st["sandbox_token"]
        h = {"X-Sandbox-Token": tok}
        assert client.post(f"/api/v1/demo/sandbox/{sid}/step", json={"action": "approve"}, headers=h).status_code == 409  # 순서 위반
        assert client.post(f"/api/v1/demo/sandbox/{sid}/step", json={"action": "ack"}, headers={"X-Sandbox-Token": "x" * 40}).status_code == 404  # 남의 토큰
        for action, step in (("ack", "acked"), ("resolve", "resolved"), ("draft", "drafted"), ("approve", "replied")):
            r = client.post(f"/api/v1/demo/sandbox/{sid}/step", json={"action": action}, headers=h)
            assert r.status_code == 200, r.text
            validate_response("sandboxStep", 200, r.json())
            assert r.json()["step"] == step
        assert r.json()["report"]["step"] == "replied" and r.json()["report"]["reply"]["text"]
        # 본 목록·지표에 안 섞인다
        assert duty.get("/api/v1/metrics/summary").json()["received"] == before
        with psycopg.connect(session_dsn()) as conn:
            code = conn.execute("select r.public_code from app.sandbox_sessions s join app.reports r on r.id = s.report_id where s.sid = %s", (sid,)).fetchone()[0]  # type: ignore[index]
            row = conn.execute("select text_masked, is_sandbox from app.reports where public_code = %s", (code,)).fetchone()
            assert row[1] is True and "1111" not in row[0]  # type: ignore[index]
            conn.execute("update app.reports set is_test = true, archived_at = now() where public_code = %s", (code,))
            conn.commit()
        assert all(i["public_code"] != code for i in duty.get("/api/v1/reports", params={"limit": 200}).json()["items"])
    finally:
        with psycopg.connect(session_dsn()) as conn:
            conn.execute("update app.settings set value = jsonb_set(value, '{sandbox}', %s::jsonb) where key = 'features'", (json.dumps(orig),))
            conn.commit()
        appsettings.invalidate()


def test_ops_status_shows_http_results_of_cron_calls_not_only_sql_success(ops):
    """R1R-06: 예약 작업 표가 SQL 성공(succeeded)만 보여 주면 호출이 401 로 막혀도 화면은 정상이다. 최근 호출 결과 수를 같이 내려 준다.
    0108 적용 전 DB(app.cron_health 없음)에서는 이 키만 빠지고 나머지는 그대로다."""
    with psycopg.connect(session_dsn(), autocommit=True) as c:
        c.execute("delete from net._http_response")
        for i in range(4):
            c.execute("insert into net._http_response (id, status_code) values (%s, 401)", (900301 + i,))
        try:
            o = ops.get("/api/v1/ops/status")
            assert o.status_code == 200, o.text
            body = o.json()
            validate_response("getOpsStatus", 200, body)
            assert body["cron_http"] == {"window_min": 15, "total": 4, "ok": 0, "purge_failed": False}, body.get("cron_http")
            assert {"job", "last_run_at", "last_status"} == set(body["cron"][0])  # 기존 키는 그대로
            c.execute("insert into net._http_response (id, status_code) values (900399, 200)")
            assert ops.get("/api/v1/ops/status").json()["cron_http"]["ok"] == 1
            c.execute("alter function app.cron_health(integer) rename to cron_health_hidden_by_test")
            try:
                o = ops.get("/api/v1/ops/status")
                assert o.status_code == 200 and "cron_http" not in o.json()
                validate_response("getOpsStatus", 200, o.json())
            finally:
                c.execute("alter function app.cron_health_hidden_by_test(integer) rename to cron_health")
        finally:
            c.execute("delete from net._http_response where id >= 900301 and id <= 900399")
