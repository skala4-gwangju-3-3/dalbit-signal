"""로그인·로그아웃·내 정보(API-10~12) + CSRF·세션 만료."""
from __future__ import annotations

import os
import uuid

import pytest

from conftest import CSRF, Api, login_cookie, sql, validate_response


def test_api10_login_ok_sets_httponly_cookie():
    a = Api()
    r = a.post("/api/v1/auth/login", json={"email": os.environ["DEMO_EMAIL_gu"], "password": os.environ["DEMO_PASSWORD_gu"]}, headers=CSRF)
    assert r.status_code == 200
    validate_response("login", 200, r.json())
    sc = r.headers.get("set-cookie", "").lower()
    assert "dalbit_session=" in sc and "httponly" in sc and "secure" in sc and "samesite=lax" in sc
    assert r.json()["role"] == "gu"


def test_api10_login_wrong_password_401_once():
    """[P-04] 틀린 비밀번호는 실행당 1번만(5번이면 IP 잠금)."""
    r = Api().post("/api/v1/auth/login", json={"email": f"qa-{uuid.uuid4().hex[:8]}@example.com", "password": "wrong-password-123"}, headers=CSRF)
    assert r.status_code == 401
    validate_response("login", 401, r.json())
    assert r.json()["code"] == "UNAUTHENTICATED"


def test_api10_login_validation_422():
    a = Api()
    for body in ({"email": "not-an-email", "password": "abcdefgh"}, {"email": "a@b.co", "password": "short"}, {"email": "a@b.co"}, {}):
        r = a.post("/api/v1/auth/login", json=body, headers=CSRF)
        assert r.status_code == 422, body
        validate_response("login", 422, r.json())


@pytest.mark.lockout
def test_api10_login_429_after_5_failures(api):
    """같은 이메일로 5번 틀리면 6번째는 429 + Retry-After. (이 IP 로그인 10분 잠김 → 끝에 시연 초기화가 rate_limits 를 비운다)
    api 픽스처를 받아 역할 로그인을 먼저 끝낸다(잠긴 뒤에 다른 시험이 로그인하지 못하는 것을 막는다)."""
    api("ops")
    a = Api()
    email = f"qa-lock-{uuid.uuid4().hex[:8]}@example.com"
    try:
        codes = [a.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-123"}, headers=CSRF).status_code for _ in range(6)]
        assert codes[-1] == 429, codes
        r = a.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password-123"}, headers=CSRF)
        assert r.status_code == 429
        validate_response("login", 429, r.json())
        assert int(r.headers["retry-after"]) > 0
    finally:
        # P7-QA-B: 이 시험이 건 로그인 잠금을 스스로 푼다(시연 초기화가 하는 'rate_limits 비우기'의 로그인 몫만).
        # 안 풀면 다음 단계(reset 시험·@reset 화면 시험)가 로그인 429로 시작도 못 한다.
        sql("delete from app.rate_limits where key like 'login:%%' and window_start > now() - interval '15 minutes'")


def test_api11_logout_ok_and_anon_401():
    """[X-02][X-08] 로그아웃 204 + 쿠키 지움, CSRF 헤더 없으면 403."""
    cookie = login_cookie("gu")
    c = Api("gu", cookie)
    r = c.post("/api/v1/auth/logout")
    assert r.status_code == 204
    sc = r.headers.get("set-cookie", "")
    assert "dalbit_session=" in sc and ("max-age=0" in sc.lower() or "expires=thu, 01 jan 1970" in sc.lower())
    r = Api().post("/api/v1/auth/logout", headers=CSRF)
    assert r.status_code == 401
    # 쿠키 인증 POST 에 CSRF 헤더가 없으면 403
    c2 = Api("gu", login_cookie("gu"))
    r = c2.post("/api/v1/auth/logout", csrf=False)
    assert r.status_code == 403


def test_api12_me_anon_and_corrupted_cookie_401(api):
    """[X-01] 세션 만료·망가진 쿠키 → 401(화면은 로그인으로)."""
    r = api(None).get("/api/v1/me")
    assert r.status_code == 401
    validate_response("getMe", 401, r.json())
    bad = Api("ops", "gAAAAAB-corrupted-session-value")
    r = bad.get("/api/v1/me")
    assert r.status_code == 401, "망가진 세션 쿠키는 401"
    r = Api().get("/api/v1/me", headers={"Authorization": "Bearer not.a.jwt"})
    assert r.status_code == 401


def test_api12_me_shape_per_role(api):
    m = api("merchant1").get("/api/v1/me").json()
    validate_response("getMe", 200, m)
    assert m["store_id"] and m["store_name"]
    d = api("duty").get("/api/v1/me").json()
    assert d["store_id"] is None and d["demo_mode"] is True
