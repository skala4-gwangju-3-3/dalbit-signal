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
    r = gclient.post("/api/v1/auth/guest")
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
