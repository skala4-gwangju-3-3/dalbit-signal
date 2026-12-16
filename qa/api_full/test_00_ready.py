"""준비 확인: 운영 주소가 살아 있고 역할 5개 세션이 맞다(API-01, API-12 기본)."""
from conftest import validate_response


def test_api01_health_ok(api):
    r = api(None).get("/api/health")
    assert r.status_code == 200
    validate_response("getHealth", 200, r.json())
    assert r.json()["checks"]["db"] == "ok"


def test_api12_me_roles(api):
    want = {"merchant1": "merchant", "merchant2": "merchant", "duty": "duty", "ops": "ops", "gu": "gu"}
    for role, expect in want.items():
        r = api(role).get("/api/v1/me")
        assert r.status_code == 200, role
        validate_response("getMe", 200, r.json())
        assert r.json()["role"] == expect
