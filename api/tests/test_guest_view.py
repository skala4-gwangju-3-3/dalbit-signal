"""심사용 둘러보기: 비밀번호 없이 보기 전용 운영 화면. 바꾸는 요청은 모두 403, QR 토큰은 안 준다."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core import auth
from app.core.errors import ApiError
from app.main import app
from tests.conftest import needs_db
from tests.contract import validate_response

CSRF = {"X-Requested-With": "dalbit-web"}


class _Req:
    def __init__(self, method: str, path: str, headers: dict[str, str] | None = None):
        self.method = method
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}

        class _U:
            pass

        self.url = _U()
        self.url.path = path

        class _S:
            pass

        self.state = _S()


@pytest.fixture(autouse=True)
def _enc_key(monkeypatch):
    monkeypatch.setenv("SESSION_ENC_KEY", "test-only-session-key-p20")


def test_guest_cookie_round_trip():
    gid = str(uuid.uuid4())
    sess = auth.unseal_session(auth.seal_guest(gid))
    assert sess == {"guest": gid, "role": "ops"}
    p = auth.guest_principal(gid)
    assert p.read_only and p.role == "ops" and p.store_id is None and p.area_ids


def test_guest_get_allowed_write_blocked():
    gid = str(uuid.uuid4())
    p = auth._guest_auth(_Req("GET", "/api/v1/reports"), gid)
    assert p.read_only
    for path in ("/api/v1/reports/x/ack", "/api/v1/push/test", "/api/v1/demo/reset", "/api/v1/notifications/1/read"):
        with pytest.raises(ApiError) as e:
            auth._guest_auth(_Req("POST", path, CSRF), gid)
        assert e.value.status == 403 and e.value.message == auth.READ_ONLY_MSG
    with pytest.raises(ApiError) as e:
        auth._guest_auth(_Req("PUT", "/api/v1/duty/roster", CSRF), gid)
    assert e.value.status == 403


def test_guest_logout_allowed_but_needs_csrf():
    gid = str(uuid.uuid4())
    assert auth._guest_auth(_Req("POST", "/api/v1/auth/logout", CSRF), gid).read_only
    with pytest.raises(ApiError) as e:
        auth._guest_auth(_Req("POST", "/api/v1/auth/logout"), gid)
    assert e.value.status == 403 and e.value.message != auth.READ_ONLY_MSG


def test_guest_bad_id_is_401():
    with pytest.raises(ApiError) as e:
        auth._guest_auth(_Req("GET", "/api/v1/me"), "not-a-uuid")
    assert e.value.status == 401


@pytest.fixture(scope="module")
def gclient():
    with TestClient(app) as c:
        yield c


@needs_db
def test_guest_flow_real_db(gclient):
    import os

    if not os.environ.get("SESSION_ENC_KEY"):
        pytest.skip("SESSION_ENC_KEY 없음")
    assert gclient.post("/api/v1/auth/guest").status_code == 403  # 출처 머리줄 없이는 발급하지 않는다
    r = gclient.post("/api/v1/auth/guest", headers=CSRF)
    assert r.status_code == 200, r.text
    me = r.json()
    validate_response("guestLogin", 200, me)
    assert me["read_only"] is True and me["role"] == "ops"
    cookie = gclient.cookies.get("dalbit_session")
    assert cookie
    h = {"Cookie": f"dalbit_session={cookie}", **CSRF}

    m = gclient.get("/api/v1/me", headers=h)
    assert m.status_code == 200 and m.json()["read_only"] is True
    validate_response("getMe", 200, m.json())

    lst = gclient.get("/api/v1/reports", headers=h)
    assert lst.status_code == 200, lst.text
    assert gclient.get("/api/v1/ops/status", headers=h).status_code == 200
    areas = gclient.get("/api/v1/areas", headers=h)
    assert areas.status_code == 200
    for a in areas.json()["areas"]:
        for z in a["zones"]:
            assert z["qr_token"] is None  # 둘러보기에는 QR 토큰을 주지 않는다

    items = lst.json().get("items") or []
    rid = items[0]["id"] if items else str(uuid.uuid4())
    for path in (f"/api/v1/reports/{rid}/ack", f"/api/v1/reports/{rid}/reply-draft", "/api/v1/push/test"):
        w = gclient.post(path, headers=h, json={})
        assert w.status_code == 403, (path, w.status_code, w.text)
        assert w.json()["message"] == auth.READ_ONLY_MSG
    # 시연 초기화는 권한 오류를 404로 숨기는 경로(hide_as_404) → 404여도 막힌 것
    w = gclient.post("/api/v1/demo/reset", headers=h, json={})
    assert w.status_code in (403, 404), w.text
    w = gclient.put("/api/v1/duty/roster", headers=h, json={})
    assert w.status_code == 403

    out = gclient.post("/api/v1/auth/logout", headers=h)
    assert out.status_code == 204


@needs_db
def test_forged_guest_cookie_is_401(gclient):
    r = gclient.get("/api/v1/me", headers={"Cookie": "dalbit_session=gAAAAAforged"})
    assert r.status_code == 401


def test_guest_does_not_see_pii_suspected_text(monkeypatch):
    """둘러보기는 로그인 없이 누구나 연다 → 개인정보 의심 건의 글과 요약은 가게 계정처럼 숨긴다. 직원 로그인은 그대로 본다."""
    from app.domain.reports import view
    from app.domain.reports.redact import HIDDEN_SUMMARY

    guest = auth.guest_principal(str(uuid.uuid4()))
    staff = auth.Principal(user_id=uuid.uuid4(), role="ops", display_name="운영")
    flagged, clean = {"ai_flags": {"pii": 0.9}}, {"ai_flags": {"pii": 0.1}}
    assert view.can_see_text(guest, flagged, 0.5) is False and view.can_see_text(guest, clean, 0.5) is True
    assert view.can_see_text(staff, flagged, 0.5) is True
    from collections import defaultdict

    row = defaultdict(lambda: None, {"is_demo_case": False, "group_size": 1, "summary_ko": "김○○ 씨가 가게 앞에서 소리를 질러요", "ai_flags": {"pii": 0.9}})
    monkeypatch.setattr(view, "deadline", lambda *a: None)  # 기한 계산은 이 시험과 무관
    assert view.core(row, guest)["summary_ko"] == HIDDEN_SUMMARY
    assert view.core(row, staff)["summary_ko"] == row["summary_ko"]
    assert view.core(defaultdict(lambda: None, {**row, "ai_flags": {"pii": 0.1}}), guest)["summary_ko"] == row["summary_ko"]


def test_guest_cookie_stops_working_when_switch_is_off(monkeypatch):
    """features.guest_view 를 끄면 이미 나간 둘러보기 쿠키도 막힌다(새 발급만 막으면 12시간 동안 닫을 방법이 없다)."""
    import asyncio

    from app.core import appsettings

    monkeypatch.setenv("SESSION_ENC_KEY", "test-session-key")
    raw = auth.seal_guest(str(uuid.uuid4()))

    class Req:
        method, headers, cookies = "GET", {}, {auth.COOKIE_NAME: raw}

        class url:  # noqa: N801
            path = "/api/v1/me"

        def __init__(self):
            self.state = type("S", (), {})()

    async def feats(on):
        async def get(key, default=None):
            return {"guest_view": on} if key == "features" else default

        monkeypatch.setattr(appsettings, "get", get)
        return await auth.authenticate(Req())

    assert asyncio.run(feats(True)).read_only is True
    with pytest.raises(ApiError) as e:
        asyncio.run(feats(False))
    assert e.value.status == 401


def test_guest_detail_hides_draft_and_memo_of_pii_suspected_report(monkeypatch):
    """개인정보 의심 건은 둘러보기 상세에서 글뿐 아니라 회신 초안·조치 메모도 내지 않는다(초안이 민원 글을 되풀이할 수 있다). 직원은 그대로."""
    import asyncio

    from app.core import appsettings
    from app.domain.mail import service as mail
    from app.domain.reports import view
    from app.routers import staff_reports

    row = {"area_id": "seongsu-cafe", "store_ids": [], "stores_j": [], "events_j": [], "text_masked": "김○○ 씨가 3동 502호 앞에서 소리를 질러요", "ai_flags": {"pii": 0.9},
           "replies_j": [{"approved_at": None, "draft_text": "3동 502호 앞 소음은 안내했어요", "lang": "ko", "draft_text_ko": None, "draft_source": "ai", "draft_created_at": None}],
           "resolve_code": None, "resolve_memo": "502호 방문", "feedback_score": None}

    class Conn:
        async def execute(self, *a):
            return self

        async def fetchone(self):
            return row

    async def get(key, default=None):
        return default

    async def off():
        return False

    monkeypatch.setattr(appsettings, "get", get)
    monkeypatch.setattr(mail, "enabled", off)
    monkeypatch.setattr(view, "detail", lambda r, p, **kw: kw)
    rid = uuid.uuid4()
    guest = asyncio.run(staff_reports.load_detail(Conn(), rid, auth.guest_principal(str(uuid.uuid4()))))
    staff = asyncio.run(staff_reports.load_detail(Conn(), rid, auth.Principal(user_id=uuid.uuid4(), role="ops", display_name="운영")))
    assert guest["text_masked"] is None and guest["draft"] is None and guest["resolve_memo"] is None
    assert staff["text_masked"] == row["text_masked"] and staff["draft"]["text"] == row["replies_j"][0]["draft_text"] and staff["resolve_memo"] == "502호 방문"
    row["ai_flags"] = {"pii": 0.1}  # 의심 건이 아니면 둘러보기에도 그대로
    ok = asyncio.run(staff_reports.load_detail(Conn(), rid, auth.guest_principal(str(uuid.uuid4()))))
    assert ok["text_masked"] == "김○○ 씨가 [상세주소] 앞에서 소리를 질러요"  # 둘러보기는 주소를 가려서(M7)
    assert ok["draft"] is not None and ok["resolve_memo"] == "502호 방문"
