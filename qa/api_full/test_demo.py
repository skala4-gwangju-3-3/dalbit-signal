"""시연 도구·셀프 체험(API-34~38). 초기화·시간 이동 정상 시험은 @reset(마지막에 따로)."""
from __future__ import annotations

import uuid

import pytest

from conftest import Api, new_report, report_id, sql, validate_response

NOPE = str(uuid.uuid4())


def _demo_case_ids() -> list[str]:
    return [str(r["id"]) for r in sql("select id from app.reports where is_demo_case and archived_at is null order by (status = 'resolved'), created_at")]


# ---- 거부(언제든 안전) ------------------------------------------------------------
def test_api34_35_36_demo_denied_as_404(api):
    """시연 도구는 ops 가 아니면(비로그인 포함) 존재를 숨기고 404."""
    for role in (None, "merchant1", "duty", "gu"):
        for path, body in (("/api/v1/demo/reset", None), (f"/api/v1/demo/reports/{NOPE}/age", {"minutes": 1200}), ("/api/v1/demo/device", {"label": "QA"})):
            r = api(role).post(path, json=body)
            assert r.status_code == 404, (role, path, r.status_code)
            op = {"reset": "demoReset", "age": "demoAgeReport", "device": "demoRegisterDevice"}[path.rsplit("/", 1)[-1]]
            validate_response(op, 404, r.json())


def test_api35_age_validation_and_non_demo_409(api, qr):
    r = api("ops").post(f"/api/v1/demo/reports/{NOPE}/age", json={"minutes": 5})
    assert r.status_code == 422
    r = api("ops").post(f"/api/v1/demo/reports/{NOPE}/age", json={"minutes": 1200})
    assert r.status_code == 404
    validate_response("demoAgeReport", 404, r.json())
    b = new_report(qr, "시연 아닌 신고 시간 이동 거부 시험")
    r = api("ops").post(f"/api/v1/demo/reports/{report_id(b['public_code'])}/age", json={"minutes": 1200})
    assert r.status_code == 409, "시연 신고가 아니면 시간 이동 409"
    validate_response("demoAgeReport", 409, r.json())


def test_api36_device_ok_and_422(api):
    """[O-12] 팀 기기 등록: 쿠키가 심기고 이름 검사."""
    r = api("ops").post("/api/v1/demo/device", json={"label": "QA-A 시험 기기"})
    assert r.status_code == 200, r.text[:200]
    validate_response("demoRegisterDevice", 200, r.json())
    assert "dalbit_team=" in r.headers.get("set-cookie", "") or "team" in r.headers.get("set-cookie", "").lower()
    for bad in ({"label": ""}, {"label": "x" * 31}, {}):
        r = api("ops").post("/api/v1/demo/device", json=bad)
        assert r.status_code == 422, bad
    sql("delete from app.team_devices where label = 'QA-A 시험 기기'")


# ---- 셀프 체험 ------------------------------------------------------------------
def test_api37_38_sandbox_full_and_errors(api):
    """[P-02][DEMO-08][DATA-06] 셀프 체험 주민→가게→당번→회신, 본 상황판·공개 조회에 안 섞임."""
    c = Api()
    r = c.post("/api/v1/demo/sandbox", json={"text": "[QA시험] 셀프 체험: 가게 앞 음악이 커요", "lang": "ko"})
    assert r.status_code == 201, r.text[:200]
    validate_response("sandboxStart", 201, r.json())
    s = r.json()
    sid, tok = s["sid"], s["sandbox_token"]
    assert s["step"] == "reported"
    step = f"/api/v1/demo/sandbox/{sid}/step"
    # 순서 어기기 409, 틀린 토큰 404, 토큰 없음 422, 잘못된 action 422
    r = c.post(step, json={"action": "approve"}, headers={"X-Sandbox-Token": tok})
    assert r.status_code == 409
    validate_response("sandboxStep", 409, r.json())
    r = c.post(step, json={"action": "ack"}, headers={"X-Sandbox-Token": "sbx_" + "0" * 32})
    assert r.status_code == 404
    validate_response("sandboxStep", 404, r.json())
    r = c.post(step, json={"action": "ack"})
    assert r.status_code == 422
    r = c.post(step, json={"action": "fly"}, headers={"X-Sandbox-Token": tok})
    assert r.status_code == 422
    for action, want in (("ack", "acked"), ("resolve", "resolved"), ("draft", "drafted")):
        body = {"action": action, **({"resolve_code": "warned"} if action == "resolve" else {})}
        r = c.post(step, json=body, headers={"X-Sandbox-Token": tok})
        assert r.status_code == 200, (action, r.text[:200])
        validate_response("sandboxStep", 200, r.json())
        assert r.json()["step"] == want
    draft = r.json()["draft"]["text"]
    r = c.post(step, json={"action": "approve", "reply_text": "연락처 010-1111-2222 로 전화 주세요"}, headers={"X-Sandbox-Token": tok})
    assert r.status_code == 422
    r = c.post(step, json={"action": "approve", "reply_text": draft + " (체험)"}, headers={"X-Sandbox-Token": tok})
    assert r.status_code == 200
    validate_response("sandboxStep", 200, r.json())
    j = r.json()
    assert j["step"] == "replied" and j["report"]["status"] == "replied" and j["report"]["reply"]["text"].endswith("(체험)")
    # 체험 신고는 직원 목록·지표·공개 조회에 안 섞인다(DATA-06)
    code = j["report"]["public_code"]
    assert code not in [i["public_code"] for i in api("ops").get("/api/v1/reports?limit=200").json()["items"]]
    assert sql("select is_sandbox from app.reports where public_code = %s", (code,))[0]["is_sandbox"] is True
    assert Api().get(f"/api/v1/public/reports/{code}?t={'0' * 32}").status_code == 404


def test_api37_sandbox_validation_422():
    for bad in ({"text": "", "lang": "ko"}, {"text": "x", "lang": "de"}, {"text": "가" * 501, "lang": "ko"}, {}):
        r = Api().post("/api/v1/demo/sandbox", json=bad)
        assert r.status_code == 422, bad


@pytest.mark.lockout
def test_api37_sandbox_many_per_ip():
    """체험 시작은 IP당 10분 200회(DB). 행사장처럼 한 IP에서 12명이 연달아 시작해도 막히지 않는다.
    200회를 넘기는 429 경계는 운영에 부하를 주지 않도록 로컬 api/tests 에서만 본다."""
    codes = [Api().post("/api/v1/demo/sandbox", json={"text": f"[QA시험] 체험 여러 명 {i}", "lang": "ko"}).status_code for i in range(12)]
    assert 429 not in codes, codes


# ---- @reset: 시간 이동·초기화 -------------------------------------------------------
@pytest.mark.reset
def test_api35_age_20h_24h_back(api):
    """[O-11][RT-04][DEMO-09] 시연 신고 한 건만 +20h(경고)→+24h(인계)→되돌리기, 다른 시연 신고는 그대로."""
    ids = _demo_case_ids()
    assert ids, "시연 신고가 없다(시연 초기화 필요)"
    rid = ids[0]
    other = ids[1] if len(ids) > 1 else None
    before_other = api("ops").get(f"/api/v1/reports/{other}").json() if other else None
    r = api("ops").post(f"/api/v1/demo/reports/{rid}/age", json={"minutes": 1200})
    assert r.status_code == 200, r.text[:200]
    validate_response("demoAgeReport", 200, r.json())
    assert r.json()["demo_shift_min"] == 1200 and r.json()["deadlines"]["reply"]["state"] in ("warn", "ok")
    r = api("ops").post(f"/api/v1/demo/reports/{rid}/age", json={"minutes": 1441})
    assert r.status_code == 200
    assert r.json()["status"] == "escalated", r.json()["status"]
    assert any(x["id"] == rid for x in api("gu").get("/api/v1/reports?tab=done&limit=200").json()["items"])
    r = api("ops").post(f"/api/v1/demo/reports/{rid}/age", json={"minutes": 0})
    assert r.status_code == 200
    assert r.json()["status"] != "escalated" and r.json()["demo_shift_min"] in (0, None)
    if other:
        after_other = api("ops").get(f"/api/v1/reports/{other}").json()
        assert after_other["status"] == before_other["status"] and after_other["demo_shift_min"] == before_other["demo_shift_min"]


@pytest.mark.reset
def test_api34_reset_ok_and_clean(api):
    """[O-10] 시연 초기화 30초 안, 합성 120(1기 켬이면 167) + 시연 3건만 남음."""
    r = api("ops").post("/api/v1/demo/reset")
    assert r.status_code == 200, r.text[:200]
    validate_response("demoReset", 200, r.json())
    j = r.json()
    on = api(None).get("/api/v1/public/config").json()["features"].get("yajang")
    expect = 167 if on else 120  # 1기 스위치 켬이면 기존 5곳 120 + 1기 6곳 47
    assert len(j["demo_case_ids"]) == 3 and j["synthetic_count"] == expect and j["took_ms"] < 30000
    items = api("ops").get("/api/v1/reports?limit=200").json()["items"]
    assert not any("[QA" in (i.get("summary_ko") or "") for i in items)
    non_syn = [i for i in items if not i["is_synthetic"]]
    assert sorted(i["id"] for i in non_syn) == sorted(j["demo_case_ids"]), "초기화 뒤 합성 아닌 신고는 시연 3건뿐"
    left = sql("select count(*)::int as n from app.reports where archived_at is null and not is_synthetic and not is_demo_case and not is_sandbox")[0]["n"]
    assert left == 0
