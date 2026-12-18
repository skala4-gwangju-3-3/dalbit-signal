"""알림·지도·신호·예방 조치·지표·운영 상태(API-24~33)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from conftest import QA_TAG, area_ids_db, new_report, report_id, sql, validate_response

NOPE = str(uuid.uuid4())


# ---- API-24/25 notifications --------------------------------------------------
def test_api24_25_notifications_ok_read_and_denied(api, qr):
    """[M-09] 새 신고 알림이 가게·운영에 오고 읽음 처리, 남의 알림은 404."""
    b = new_report(qr, "가게 앞 소음 알림 시험")
    items = []
    for _ in range(5):
        r = api("merchant1").get("/api/v1/notifications")
        assert r.status_code == 200
        validate_response("listNotifications", 200, r.json())
        items = [x for x in r.json()["items"] if x["public_code"] == b["public_code"]]
        if items:
            break
    assert items, "새 민원 알림이 가게에 없다"
    nid = items[0]["id"]
    unread0 = r.json()["unread"]
    ids0 = {x["id"] for x in r.json()["items"]}
    r = api("merchant1").post(f"/api/v1/notifications/{nid}/read")
    assert r.status_code == 204
    r = api("merchant1").post(f"/api/v1/notifications/{nid}/read")
    assert r.status_code == 204, "두 번 읽음은 그대로 204(멱등)"
    after = api("merchant1").get("/api/v1/notifications").json()
    # 같은 때 도는 화면 시험이 새 신고를 만들면 새 알림이 더 생긴다(12/17 다른 시험과 동시에 돌릴 때 9≤8로 재현) → 그만큼은 빼고 본다.
    fresh = sum(1 for x in after["items"] if x["id"] not in ids0 and not x["read_at"])
    assert after["unread"] <= unread0 - 1 + fresh or after["unread"] == 0
    assert next(x for x in after["items"] if x["id"] == nid)["read_at"]
    # 남의 알림(가게 알림을 자치구가) → 404, 없는 번호 → 404
    r = api("gu").post(f"/api/v1/notifications/{nid}/read")
    assert r.status_code == 404
    validate_response("readNotification", 404, r.json())
    r = api("merchant1").post("/api/v1/notifications/999999999/read")
    assert r.status_code == 404
    r = api(None).get("/api/v1/notifications")
    assert r.status_code == 401
    validate_response("listNotifications", 401, r.json())
    r = api("duty").get("/api/v1/notifications?since=yesterday")
    assert r.status_code == 422
    r = api("duty").get("/api/v1/notifications", params={"since": (datetime.now(UTC) - timedelta(minutes=5)).isoformat()})
    assert r.status_code == 200
    # 운영(ops)도 새 신고 알림을 받는다
    assert any(x["public_code"] == b["public_code"] for x in api("ops").get("/api/v1/notifications").json()["items"])


# ---- API-26 areas -------------------------------------------------------------
def test_api26_areas_ok_qr_only_for_ops(api):
    r = api("ops").get("/api/v1/areas")
    assert r.status_code == 200
    validate_response("listAreas", 200, r.json())
    zones = [z for a in r.json()["areas"] for z in a["zones"]]
    assert zones and all(z.get("qr_token") for z in zones), "ops는 QR 인쇄용 토큰을 받는다"
    for role in ("duty", "merchant1", "gu"):
        r = api(role).get("/api/v1/areas")
        assert r.status_code == 200, role
        validate_response("listAreas", 200, r.json())
        assert not any(z.get("qr_token") for a in r.json()["areas"] for z in a["zones"]), f"{role}에게 QR 토큰이 보이면 안 된다"
    r = api(None).get("/api/v1/areas")
    assert r.status_code == 401
    validate_response("listAreas", 401, r.json())


def test_api26_five_areas_twenty_zones_from_db(api):
    """운영자에게 운영 상권 전부(DB 수)가 순서대로, 구역도 DB 수만큼. 새 상권 QR·예보 대 실제·신고 0건 목록이 정상."""
    ids = area_ids_db()
    zones = sql("select id, area_id, qr_token from app.zones where area_id = any(%s) order by id", (ids,))
    r = api("ops").get("/api/v1/areas")
    assert r.status_code == 200
    assert [a["id"] for a in r.json()["areas"]] == ids
    assert sum(len(a["zones"]) for a in r.json()["areas"]) == len(zones)
    assert all(len(a["zones"]) == 4 and len(a["stores"]) == 12 for a in r.json()["areas"] if not a["id"].startswith("yj-"))  # 1기 6곳은 구역 수가 다르다
    new = [a for a in ids if a not in ("seongsu-cafe", "kondae")]
    for z in [z for z in zones if z["area_id"] in new]:
        r = api(None).get(f"/api/v1/public/zones/{z['qr_token']}")
        assert r.status_code == 200 and r.json()["zone_id"] == z["id"], z["id"]
        validate_response("getPublicZone", 200, r.json())
    night = (datetime.now(UTC) + timedelta(hours=9) - timedelta(hours=6)).date()  # 그 밤의 날짜(KST, 00~05시는 전날 밤)
    for a in new:
        r = api("ops").get(f"/api/v1/signals/compare?area={a}&date={night.isoformat()}")
        assert r.status_code == 200, a
        validate_response("getSignalCompare", 200, r.json())
        first_zone = next(z["id"] for z in zones if z["area_id"] == a)
        r = api("ops").get(f"/api/v1/reports?zone={first_zone}")
        assert r.status_code == 200, a
        # 새 상권에 실제 신고는 없다(1기 6곳은 가상 신고 47건이 있어 is_synthetic은 뺀다). 같은 때 도는 화면 시험(10_roles 사당역 QR 신고)이
        # 만든 [QA시험] 신고는 잠깐 보일 수 있으니 뺀다(12/17 다른 시험과 동시에 돌릴 때 1건씩 재현).
        ids = [i["id"] for i in r.json()["items"]]
        rows = sql("select id, is_test, is_synthetic, text_masked from app.reports where id = any(%s::uuid[])", (ids,)) if ids else []
        assert len(rows) == len(ids), a
        real = [x["id"] for x in rows if not x["is_test"] and not x["is_synthetic"] and not x["text_masked"].startswith(QA_TAG)]
        assert real == [], a


# ---- API-27 signals board -----------------------------------------------------
def test_api27_signal_board_ok_whatif_and_errors(api):
    for role in ("merchant1", "duty", "ops", "gu"):
        r = api(role).get("/api/v1/signals?area=seongsu-cafe")
        assert r.status_code == 200, (role, r.text[:200])
        validate_response("getSignalBoard", 200, r.json())
    r = api("ops").get("/api/v1/signals?area=kondae&run=live&wi_congest=붐빔&wi_temp_c=3&wi_precip=true")
    assert r.status_code == 200
    validate_response("getSignalBoard", 200, r.json())
    r = api(None).get("/api/v1/signals?area=seongsu-cafe")
    assert r.status_code == 401
    for q in ("area=gangnam", "area=seongsu-cafe&run=daily_99", "area=seongsu-cafe&wi_temp_c=99", "area=seongsu-cafe&wi_congest=매우", "", "area=seongsu-cafe&date=2026-13-40"):
        r = api("ops").get(f"/api/v1/signals?{q}")
        assert r.status_code == 422, q
        validate_response("getSignalBoard", 422, r.json())
    # 자료 없는 날짜의 15시 예보: 계약상 404는 없는 상권뿐이다 → 200 + 빈 칸(화면은 '신호 자료가 없습니다')
    r = api("ops").get("/api/v1/signals?area=seongsu-cafe&run=daily_15&date=2020-01-01")
    assert r.status_code == 200
    validate_response("getSignalBoard", 200, r.json())
    assert r.json()["cells"] == [], "2020-01-01 예보 칸이 있으면 안 된다"


# ---- API-28 signals compare ---------------------------------------------------
def test_api28_compare_ok_or_404_and_errors(api):
    kst = (datetime.now(UTC) + timedelta(hours=9)).date()
    got = []
    for d in (kst, kst - timedelta(days=1)):
        r = api("ops").get(f"/api/v1/signals/compare?area=seongsu-cafe&date={d.isoformat()}")
        assert r.status_code == 200, r.text[:200]
        validate_response("getSignalCompare", r.status_code, r.json())
        got.append(r.status_code)
    r = api("ops").get("/api/v1/signals/compare?area=seongsu-cafe&date=2020-01-01")
    assert r.status_code == 200, "자료 없는 날도 200(빈 비교). 404는 없는 상권뿐"
    validate_response("getSignalCompare", 200, r.json())
    r = api(None).get(f"/api/v1/signals/compare?area=seongsu-cafe&date={kst}")
    assert r.status_code == 401
    r = api("ops").get("/api/v1/signals/compare?area=seongsu-cafe")
    assert r.status_code == 422, "date 없음은 422"


# ---- API-29/30 actions --------------------------------------------------------
def test_api29_actions_list_roles(api):
    r = api("merchant1").get("/api/v1/actions")
    assert r.status_code == 200
    validate_response("listActions", 200, r.json())
    r = api("merchant1").get("/api/v1/actions?preview=true")
    assert r.status_code == 200
    validate_response("listActions", 200, r.json())
    assert r.json()["assumed"] is True
    r = api("duty").get("/api/v1/actions")
    assert r.status_code == 200 and r.json()["items"] == []
    r = api("gu").get("/api/v1/actions")
    assert r.status_code == 403
    validate_response("listActions", 403, r.json())
    r = api(None).get("/api/v1/actions")
    assert r.status_code == 401
    r = api("merchant1").get("/api/v1/actions?date=tomorrow")
    assert r.status_code == 422


def test_api30_action_done_ok_409_403_then_restore(api):
    """[M-08] 할 일 '했어요'. 오늘 밤이 모두 초록이면 할 일이 없다 → 지난 날짜(2026-01-01)에 시험용 할 일 한 줄을 넣고 끝에 지운다."""
    r = api("duty").post(f"/api/v1/actions/{NOPE}/done")
    assert r.status_code == 404
    r = api("gu").post(f"/api/v1/actions/{NOPE}/done")
    assert r.status_code == 403
    store1 = api("merchant1").get("/api/v1/me").json()["store_id"]
    sig = sql("select id from app.signals where zone_id = 'SS-2' order by computed_at desc limit 1")
    assert sig, "신호가 하나도 없다"
    aid = str(sql(
        "insert into app.actions (signal_id, store_id, zone_id, target_date, hour, level, text, due_time) "
        "values (%s, %s, 'SS-2', '2026-01-01', 22, 'yellow', '[QA시험] 22시 전 테라스 정리', '21:30') returning id",
        (sig[0]["id"], store1))[0]["id"])
    try:
        r = api("merchant2").post(f"/api/v1/actions/{aid}/done")
        if r.status_code != 403:  # 같은 구역 가게라도 할 일은 가게별이다
            assert sql("select store_id from app.actions where id = %s", (aid,))[0]["store_id"] is not None
            assert r.status_code == 403, f"다른 가게 할 일 완료 → {r.status_code}"
        r = api("duty").post(f"/api/v1/actions/{aid}/done")
        assert r.status_code == 403
        validate_response("markActionDone", 403, r.json())
        r = api("merchant1").post(f"/api/v1/actions/{aid}/done")
        assert r.status_code == 200, r.text[:200]
        validate_response("markActionDone", 200, r.json())
        assert r.json()["done_at"]
        r = api("merchant1").post(f"/api/v1/actions/{aid}/done")
        assert r.status_code == 409
        validate_response("markActionDone", 409, r.json())
    finally:  # 시험 줄을 지운다
        sql("delete from app.actions where id = %s", (aid,))


# ---- API-31 metrics summary ---------------------------------------------------
def test_api31_metrics_summary_roles_and_422(api):
    for role in ("duty", "ops", "gu"):
        r = api(role).get("/api/v1/metrics/summary")
        assert r.status_code == 200, role
        validate_response("getMetricsSummary", 200, r.json())
    r = api("merchant1").get("/api/v1/metrics/summary")
    assert r.status_code == 403
    validate_response("getMetricsSummary", 403, r.json())
    r = api(None).get("/api/v1/metrics/summary")
    assert r.status_code == 401
    now = datetime.now(UTC)
    r = api("ops").get("/api/v1/metrics/summary", params={"from": now.isoformat(), "to": (now - timedelta(days=1)).isoformat()})
    assert r.status_code == 422
    r = api("ops").get("/api/v1/metrics/summary?from=garbage")
    assert r.status_code == 422


# ---- API-32 metrics report ----------------------------------------------------
def test_api32_metrics_report_ok_and_errors(api):
    kst = (datetime.now(UTC) + timedelta(hours=9)).date()
    q = {"from": (kst - timedelta(days=6)).isoformat(), "to": kst.isoformat()}
    r = api("ops").get("/api/v1/metrics/report", params=q)
    assert r.status_code == 200, r.text[:200]
    validate_response("getMonthlyReport", 200, r.json())
    j = r.json()
    if j["narrative"] is not None:
        assert j["narrative_checked"] is True, "검사를 통과하지 못한 문장이 나가면 안 된다"
    for role in ("duty", "gu"):
        assert api(role).get("/api/v1/metrics/report", params=q).status_code == 200
    r = api("merchant1").get("/api/v1/metrics/report", params=q)
    assert r.status_code == 403
    validate_response("getMonthlyReport", 403, r.json())
    r = api("ops").get("/api/v1/metrics/report", params={"from": q["to"], "to": q["from"]})
    assert r.status_code == 422
    r = api("ops").get("/api/v1/metrics/report")
    assert r.status_code == 422


# ---- API-33 ops status --------------------------------------------------------
def test_api33_ops_status_ok_and_denied(api):
    """[O-19] 시스템 화면 자료: 수집 4종·AI 상한·시연 모드."""
    r = api("ops").get("/api/v1/ops/status")
    assert r.status_code == 200
    validate_response("getOpsStatus", 200, r.json())
    j = r.json()
    assert j["ai"]["cap_usd"] > 0 and j["demo_mode"] is True
    assert {c["source"] for c in j["collector"]} >= {"ppltn", "citydata", "sdot", "kma"}
    for role in ("duty", "merchant1", "gu"):
        r = api(role).get("/api/v1/ops/status")
        assert r.status_code == 403, role
        validate_response("getOpsStatus", 403, r.json())
    assert api(None).get("/api/v1/ops/status").status_code == 401


def test_api33_ops_status_ai_cost_matches_db(api):
    """시스템 화면의 오늘 AI 호출 수·비용 = DB app.ai_calls 오늘(KST) 운영(env='prod') 집계.
    45df382부터 시스템 화면은 시험(ci·dev) 호출을 빼고 운영 호출만 센다(api/app/routers/ops.py get_ops_status)."""
    j = api("ops").get("/api/v1/ops/status").json()["ai"]
    db = sql(
        "select count(*)::int as calls, coalesce(sum(cost_usd),0)::float as cost from app.ai_calls"
        " where env = 'prod'"
        " and created_at >= date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul'"
    )[0]
    assert abs(j["today_calls"] - db["calls"]) <= 3, (j, db)  # 그 사이 분류가 몇 건 더 돌 수 있다
    assert abs(j["today_cost_usd"] - db["cost"]) < 0.001


_ = report_id
