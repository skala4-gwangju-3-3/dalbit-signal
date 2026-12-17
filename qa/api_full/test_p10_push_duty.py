"""P10 웹 푸시·당번표·현황 요약(운영 주소). API-P10-1~6.

- 가짜 FCM 주소(https://fcm.googleapis.com/fcm/send/qa-…)로만 기기를 등록하고 끝에 지운다. 시험 알림(push/test)은 부르지 않는다
  (그 역할로 알림을 켠 실제 휴대폰이 울린다).
- 근무 칸 PUT 은 3주 뒤 한 주에만 쓰고 끝나면 비운다(이번 주 근무 칸·시연 초기화 칸은 건드리지 않는다).
"""
from __future__ import annotations

import base64
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from conftest import sql, validate_response
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

KST = timezone(timedelta(hours=9))


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _sub() -> dict:
    k = ec.generate_private_key(ec.SECP256R1())
    pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    keys = {"p256dh": _b64u(pub), "auth": _b64u(secrets.token_bytes(16))}
    return {"endpoint": f"https://fcm.googleapis.com/fcm/send/qa-{uuid.uuid4().hex}", "keys": keys}


def test_p10_push_config_public(api):
    """[P10-1] 설정: 키가 있으면 공개 키, 켜짐 여부 그대로."""
    r = api(None).get("/api/v1/public/push/config")
    assert r.status_code == 200
    validate_response("getPushConfig", 200, r.json())
    j = r.json()
    if j["enabled"]:
        assert j["vapid_public_key"] and len(base64.urlsafe_b64decode(j["vapid_public_key"] + "==")) == 65


def test_p10_staff_subscribe_fake_fcm_and_delete(api):
    """[P10-2] 가짜 FCM 주소 등록 → DB 1줄 → 끄기 → 0줄. 허용 목록 밖 주소는 422, 로그인 없으면 401."""
    s = _sub()
    try:
        r = api("duty").post("/api/v1/push/subscriptions", json=s)
        assert r.status_code == 204, r.text[:200]
        assert sql("select count(*)::int as n from app.push_subscriptions where endpoint = %s", (s["endpoint"],))[0]["n"] == 1
        r = api("duty").call("DELETE", "/api/v1/push/subscriptions", json={"endpoint": s["endpoint"]})
        assert r.status_code == 204
        assert sql("select count(*)::int as n from app.push_subscriptions where endpoint = %s", (s["endpoint"],))[0]["n"] == 0
        bad = {**s, "endpoint": "https://169.254.169.254/latest/meta-data"}
        r = api("duty").post("/api/v1/push/subscriptions", json=bad)
        assert r.status_code == 422
        validate_response("addPushSubscription", 422, r.json())
        assert api(None).post("/api/v1/push/subscriptions", json=s).status_code == 401
    finally:
        sql("delete from app.push_subscriptions where endpoint = %s", (s["endpoint"],))


def test_p10_duty_now_shape(api):
    """[P10-3] 지금 당번: 상권마다 칸 사용 여부·지금·다음·빈 시간·내 당번 여부."""
    for role in ("duty", "ops", "merchant1", "gu"):
        r = api(role).get("/api/v1/duty/now")
        assert r.status_code == 200, role
        validate_response("getDutyNow", 200, r.json())
    items = {x["area_id"]: x for x in api("ops").get("/api/v1/duty/now").json()["items"]}
    assert items["seongsu-cafe"]["roster_used"] is True
    assert api(None).get("/api/v1/duty/now").status_code == 401


def test_p10_roster_put_three_weeks_ahead_then_clear(api):
    """[P10-4] 근무 칸 통째 바꾸기: 3주 뒤 한 주에만 쓰고 비운다. 겹치면 422, 운영 아니면 403."""
    frm = (datetime.now(KST) + timedelta(days=21)).replace(hour=12, minute=0, second=0, microsecond=0)
    to = frm + timedelta(days=7)
    q = {"area_id": "seongsu-cafe", "from": frm.isoformat(), "to": to.isoformat()}
    r = api("ops").get("/api/v1/duty/roster", params=q)
    assert r.status_code == 200
    validate_response("getDutyRoster", 200, r.json())
    before = r.json()["items"]
    people = [p["user_id"] for p in r.json()["people"]]
    assert len(people) >= 2
    h = [(frm + timedelta(hours=x)).isoformat() for x in (6, 10, 14)]
    body = {"area_id": "seongsu-cafe", "from": frm.isoformat(), "to": to.isoformat(), "shifts": [
        {"starts_at": h[0], "ends_at": h[1], "user_id": people[0], "backup_user_id": people[1]},
        {"starts_at": h[1], "ends_at": h[2], "user_id": people[1]},
    ]}
    try:
        r = api("ops").call("PUT", "/api/v1/duty/roster", json=body)
        assert r.status_code == 200, r.text[:300]
        validate_response("putDutyRoster", 200, r.json())
        assert len(r.json()["items"]) == 2
        overlap = {**body, "shifts": [body["shifts"][0], {**body["shifts"][1], "starts_at": (frm + timedelta(hours=9)).isoformat()}]}
        r = api("ops").call("PUT", "/api/v1/duty/roster", json=overlap)
        assert r.status_code == 422
        validate_response("putDutyRoster", 422, r.json())
        assert api("duty").call("PUT", "/api/v1/duty/roster", json=body).status_code == 403
    finally:
        r = api("ops").call("PUT", "/api/v1/duty/roster", json={**body, "shifts": []})
        assert r.status_code == 200 and r.json()["items"] == []
        sql("delete from app.roster_changes where area_id = 'seongsu-cafe' and from_at = %s and to_at = %s", (frm, to))
    assert before == [], "3주 뒤 칸이 원래 비어 있어야(이번 주 칸을 건드리지 않음)"


def test_p10_ops_brief(api):
    """[P10-5] 단톡방 현황 요약: 600자 이하, 신고 글 없음, 운영·자치구만."""
    for role in ("ops", "gu"):
        r = api(role).get("/api/v1/ops/brief")
        assert r.status_code == 200
        validate_response("getOpsBrief", 200, r.json())
        t = r.json()["text"]
        assert len(t) <= 600 and t.startswith("달빛신호등 운영 현황") and "[QA시험]" not in t
    for role in ("duty", "merchant1"):
        assert api(role).get("/api/v1/ops/brief").status_code == 403


def test_p10_notifications_new_fields(api):
    """[P10-6] 알림 목록: area_id·count·starts_at 필드(계약 Notification)."""
    for role in ("ops", "duty", "merchant1", "gu"):
        r = api(role).get("/api/v1/notifications")
        assert r.status_code == 200
        validate_response("listNotifications", 200, r.json())
        for it in r.json()["items"]:
            assert {"area_id", "count", "starts_at"} <= set(it)
