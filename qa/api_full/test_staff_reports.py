"""직원 신고 API(API-13~23): 목록·상세·열람·조치·되돌리기·재분류·가리기·초안·회신·인계·숨김. 권한·422·409·CSRF.
한 신고로 처음부터 끝까지 가는 흐름(test_api15_to_21_lifecycle)과, 작업별 거부 시험으로 나눈다.
"""
from __future__ import annotations

import time
import uuid

import pytest

from conftest import Api, fresh_window, new_report, report_id, sql, validate_response

NOPE = str(uuid.uuid4())


@pytest.fixture(scope="module")
def store1(api) -> str:
    return api("merchant1").get("/api/v1/me").json()["store_id"]


@pytest.fixture(scope="module")
def solo(api, qr, store1):
    """merchant1 가게에만 배정된 신고(다른 가게 접근 거부 시험용)."""
    b = new_report(qr, "가게 앞 쓰레기봉투가 터져 있어요")
    rid = report_id(b["public_code"])
    r = api("duty").post(f"/api/v1/reports/{rid}/reassign", json={"store_ids": [store1], "reason": "QA 다른 가게 거부 시험"})
    assert r.status_code == 200, r.text[:200]
    validate_response("reassignReport", 200, r.json())
    assert [s["id"] for s in r.json()["stores"]] == [store1]
    return {**b, "id": rid}


# ---- API-13 listReports -------------------------------------------------------
def test_api13_list_ok_roles_and_tabs(api, qr):
    b = new_report(qr, "가게 앞 테이블이 인도를 막고 있어요")
    for role in ("merchant1", "duty", "ops", "gu"):
        r = api(role).get("/api/v1/reports?limit=200")
        assert r.status_code == 200, role
        validate_response("listReports", 200, r.json())
        assert b["public_code"] in [i["public_code"] for i in r.json()["items"]], role
    for tab in ("review", "open", "awaiting_reply", "done", "all"):
        r = api("ops").get(f"/api/v1/reports?tab={tab}&limit=200")
        assert r.status_code == 200
        validate_response("listReports", 200, r.json())
    r = api("ops").get("/api/v1/reports?zone=SS-2&status=assigned&include_synthetic=false&limit=200")
    assert r.status_code == 200
    items = r.json()["items"]
    assert all(i["zone_id"] == "SS-2" and i["status"] == "assigned" and not i["is_synthetic"] for i in items)
    # since: 지금 이후로는 바뀐 것이 없다
    r = api("ops").get("/api/v1/reports", params={"since": r.json()["server_time"]})
    assert r.status_code == 200 and isinstance(r.json()["removed_ids"], list)


def test_api13_list_denied_and_422(api):
    r = api(None).get("/api/v1/reports")
    assert r.status_code == 401
    validate_response("listReports", 401, r.json())
    for q in ("tab=bogus", "limit=0", "limit=201", "since=not-a-date", "include_synthetic=maybe"):
        r = api("ops").get(f"/api/v1/reports?{q}")
        assert r.status_code == 422, q
        assert r.json()["code"] == "VALIDATION_FAILED"


def test_api13_merchant_other_store_not_listed(api, solo):
    codes2 = [i["public_code"] for i in api("merchant2").get("/api/v1/reports?limit=200").json()["items"]]
    assert solo["public_code"] not in codes2
    codes1 = [i["public_code"] for i in api("merchant1").get("/api/v1/reports?limit=200").json()["items"]]
    assert solo["public_code"] in codes1


# ---- API-14 getReport ---------------------------------------------------------
def test_api14_detail_ok_and_denied(api, solo):
    for role in ("merchant1", "duty", "ops", "gu"):
        r = api(role).get(f"/api/v1/reports/{solo['id']}")
        assert r.status_code == 200, role
        validate_response("getReport", 200, r.json())
    r = api("merchant2").get(f"/api/v1/reports/{solo['id']}")
    assert r.status_code == 403
    validate_response("getReport", 403, r.json())
    r = api(None).get(f"/api/v1/reports/{solo['id']}")
    assert r.status_code == 401
    for bad in (NOPE, "not-a-uuid"):
        r = api("ops").get(f"/api/v1/reports/{bad}")
        assert r.status_code == 404, bad
        validate_response("getReport", 404, r.json())


# ---- API-15~17 열람·조치·되돌리기: 거부 ------------------------------------------
def test_api15_16_17_other_store_and_gu_denied(api, solo):
    """[M-07][G-03][X-08] 다른 가게·자치구·비로그인 거부, CSRF 헤더 없는 쿠키 POST 403."""
    for path, body in (("ack", None), ("resolve", {"code": "cleaned"}), ("undo", {"event_id": 1})):
        r = api("merchant2").post(f"/api/v1/reports/{solo['id']}/{path}", json=body)
        assert r.status_code == 403, path
        r = api("gu").post(f"/api/v1/reports/{solo['id']}/{path}", json=body)
        assert r.status_code == 403, f"gu {path}"
        r = api(None).post(f"/api/v1/reports/{solo['id']}/{path}", json=body)
        assert r.status_code == 401, f"anon {path}"
    # CSRF: 쿠키 인증 POST 에 X-Requested-With 없으면 403
    r = api("merchant1").post(f"/api/v1/reports/{solo['id']}/ack", csrf=False)
    assert r.status_code == 403
    r = api("merchant1").post(f"/api/v1/reports/{NOPE}/ack")
    assert r.status_code == 404


# ---- 한 신고 처음부터 끝까지: 열람·되돌리기·조치·초안·회신·만족도 -------------------------
def test_api15_to_21_lifecycle(api, qr):
    """[M-03][M-04][M-05][M-06][D-04][D-05][D-07][R-12][R-13] 한 신고로 열람·되돌리기·조치·초안·회신 거절·승인·만족도."""
    b = new_report(qr, "밤 11시인데 가게 앞에서 음악 소리가 너무 커요")
    rid = report_id(b["public_code"])
    m1, duty = api("merchant1"), api("duty")
    # 조치는 열람 뒤에만(409)
    r = m1.post(f"/api/v1/reports/{rid}/resolve", json={"code": "warned"})
    assert r.status_code == 409
    validate_response("resolveReport", 409, r.json())
    # 열람
    r = m1.post(f"/api/v1/reports/{rid}/ack")
    assert r.status_code == 200, r.text[:200]
    validate_response("ackReport", 200, r.json())
    d = r.json()
    assert d["status"] == "acked" and d["undo_until"]
    ack_ev = [e for e in d["events"] if e["type"] == "acked"][-1]["id"]
    # 두 번 열람 → 409 ALREADY_DONE
    r = m1.post(f"/api/v1/reports/{rid}/ack")
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_DONE"
    validate_response("ackReport", 409, r.json())
    # 남의 작업 되돌리기 → 403, 틀린 event_id → 409, 잘못된 본문 → 422
    r = duty.post(f"/api/v1/reports/{rid}/undo", json={"event_id": ack_ev})
    assert r.status_code == 403
    validate_response("undoReportAction", 403, r.json())
    r = m1.post(f"/api/v1/reports/{rid}/undo", json={"event_id": ack_ev + 999})
    assert r.status_code == 409
    validate_response("undoReportAction", 409, r.json())
    r = m1.post(f"/api/v1/reports/{rid}/undo", json={"event_id": "x"})
    assert r.status_code == 422
    # 되돌리기(10초 안) → assigned
    r = m1.post(f"/api/v1/reports/{rid}/undo", json={"event_id": ack_ev})
    assert r.status_code == 200, r.text[:200]
    validate_response("undoReportAction", 200, r.json())
    assert r.json()["status"] == "assigned"
    # 다시 열람 → 조치(잘못된 코드 422, 메모 201자 422)
    d = m1.post(f"/api/v1/reports/{rid}/ack").json()
    for bad in ({"code": "fixed"}, {"code": "cleaned", "memo": "가" * 201}, {}):
        r = m1.post(f"/api/v1/reports/{rid}/resolve", json=bad)
        assert r.status_code == 422, bad
        validate_response("resolveReport", 422, r.json())
    r = m1.post(f"/api/v1/reports/{rid}/resolve", json={"code": "warned", "memo": "QA 시험 메모"})
    assert r.status_code == 200
    validate_response("resolveReport", 200, r.json())
    assert r.json()["status"] == "resolved" and r.json()["resolve_memo"] == "QA 시험 메모"
    res_ev = [e for e in r.json()["events"] if e["type"] == "resolved"][-1]["id"]
    r = m1.post(f"/api/v1/reports/{rid}/resolve", json={"code": "warned"})
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_DONE"
    # 10초 지나면 되돌리기 409
    time.sleep(11)
    r = m1.post(f"/api/v1/reports/{rid}/undo", json={"event_id": res_ev})
    assert r.status_code == 409, "10초가 지나면 되돌릴 수 없다"
    # 초안: 가게 403, 당번 200
    r = m1.post(f"/api/v1/reports/{rid}/reply-draft")
    assert r.status_code == 403
    validate_response("createReplyDraft", 403, r.json())
    r = duty.post(f"/api/v1/reports/{rid}/reply-draft")
    assert r.status_code == 200, r.text[:200]
    validate_response("createReplyDraft", 200, r.json())
    draft = r.json()["text"]
    assert len(draft) >= 5
    # 가게는 초안을 못 본다
    md = m1.get(f"/api/v1/reports/{rid}").json()
    assert md["replies"]["draft"] is None
    dd = duty.get(f"/api/v1/reports/{rid}").json()
    assert dd["replies"]["draft"] and dd["replies"]["draft"]["text"] == draft
    # 회신 거절: 전화번호·링크·너무 짧음·잘못된 kind
    for bad, code in (({"text": "010-1234-5678 로 연락 주세요. 조치했습니다.", "kind": "final"}, "REPLY_REJECTED"),
                      ({"text": "자세한 내용은 https://example.com 을 보세요.", "kind": "final"}, "REPLY_REJECTED"),
                      ({"text": "네", "kind": "final"}, "VALIDATION_FAILED"),
                      ({"text": draft, "kind": "done"}, "VALIDATION_FAILED")):
        r = duty.post(f"/api/v1/reports/{rid}/reply", json=bad)
        assert r.status_code == 422, bad
        validate_response("approveReply", 422, r.json())
        assert r.json()["code"] == code, (bad, r.json())
    r = m1.post(f"/api/v1/reports/{rid}/reply", json={"text": draft, "kind": "final"})
    assert r.status_code == 403
    # 승인
    text = draft + " (QA 시험)"
    r = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": text, "kind": "final"})
    assert r.status_code == 200, r.text[:300]
    validate_response("approveReply", 200, r.json())
    assert r.json()["status"] == "replied" and r.json()["replies"]["approved"][-1]["text"] == text
    r = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": text, "kind": "final"})
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_DONE"
    validate_response("approveReply", 409, r.json())
    # 주민 화면에 회신 + 만족도 1번만
    c = Api()
    s = c.get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}").json()
    assert s["status"] == "replied" and s["reply"]["text"] == text and s["feedback_allowed"] is True
    assert [x["done_at"] is not None for x in s["steps"]] == [True, True, True, True]
    r = c.post(f"/api/v1/public/reports/{b['public_code']}/feedback?t={b['status_token']}", json={"score": 5})
    assert r.status_code == 204
    r = c.post(f"/api/v1/public/reports/{b['public_code']}/feedback?t={b['status_token']}", json={"score": 4})
    assert r.status_code == 409 and r.json()["code"] == "ALREADY_DONE"
    s = c.get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}").json()
    assert s["feedback_score"] == 5 and s["feedback_allowed"] is False and s["poll_after_ms"] == 0


def test_api21_final_before_resolve_409_progress_ok(api, qr):
    """[D-08] 조치 전 최종 회신 409, 진행 안내는 상태 그대로 + 주민에게 진행 안내."""
    b = new_report(qr, "골목에 담배꽁초가 너무 많아요")
    rid = report_id(b["public_code"])
    duty = api("duty")
    r = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": "확인했습니다. 가게에 안내하겠습니다.", "kind": "final"})
    assert r.status_code == 409
    validate_response("approveReply", 409, r.json())
    r = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": "신고를 확인했고 가게에 안내하고 있습니다.", "kind": "progress"})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["status"] in ("assigned", "received")
    s = Api().get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}").json()
    assert s["reply"] and s["reply"]["kind"] == "progress"
    assert any(t["kind"] == "progress_note" for t in s["timeline"])
    # 진행 안내는 '회신' 단계가 아니다: 4단계 표시·만족도는 최종 회신 뒤에만(SPEC 209 접수→열람→조치→회신, openapi kind=progress '상태는 그대로')
    assert s["step"] != "replied" and s["steps"][3]["done_at"] is None, (s["step"], s["steps"])
    assert s["feedback_allowed"] is False, "진행 안내만 받은 주민에게 만족도를 묻는다"
    r = api("gu").post(f"/api/v1/reports/{rid}/reply", json={"text": "자치구가 보내는 회신입니다.", "kind": "progress"})
    assert r.status_code == 403


# ---- API-18 reassign ----------------------------------------------------------
def test_api18_reassign_ok_422_403(api, qr):
    """[D-09] 재분류: 사람 분류로 바뀌고 검토 필요가 풀린다."""
    b = new_report(qr, "가게 앞에 오토바이가 인도를 막고 있어요")
    rid = report_id(b["public_code"])
    r = api("ops").post(f"/api/v1/reports/{rid}/reassign", json={"category": "passage", "urgency": "low", "reason": "QA 재분류"})
    assert r.status_code == 200, r.text[:200]
    validate_response("reassignReport", 200, r.json())
    d = r.json()
    assert d["category"] == "passage" and d["urgency"] == "low" and d["ai_source"] == "human" and d["needs_review"] is False
    assert any(e["type"] == "reassigned" for e in d["events"])
    for bad in ({"reason": "이유만"}, {"category": "music", "reason": "x"}, {"category": "noise"}, {"category": "noise", "reason": ""},
                {"store_ids": [NOPE], "reason": "없는 가게"}):
        r = api("duty").post(f"/api/v1/reports/{rid}/reassign", json=bad)
        assert r.status_code == 422, bad
        validate_response("reassignReport", 422, r.json())
    for role in ("merchant1", "gu"):
        r = api(role).post(f"/api/v1/reports/{rid}/reassign", json={"category": "noise", "reason": "x"})
        assert r.status_code == 403, role
        validate_response("reassignReport", 403, r.json())
    r = api("duty").post(f"/api/v1/reports/{NOPE}/reassign", json={"category": "noise", "reason": "x"})
    assert r.status_code == 404


# ---- API-19 mask --------------------------------------------------------------
def test_api19_mask_ok_422_403(api, qr):
    b = new_report(qr, "옆집 김철수 씨 가게가 시끄러워요")
    rid = report_id(b["public_code"])
    text = api("duty").get(f"/api/v1/reports/{rid}").json()["text_masked"]
    i = text.index("김철수")
    r = api("duty").post(f"/api/v1/reports/{rid}/mask", json={"spans": [{"start": i, "end": i + 3}]})
    assert r.status_code == 200, r.text[:200]
    validate_response("maskReportText", 200, r.json())
    assert "김철수" not in r.json()["text_masked"] and "○○○" in r.json()["text_masked"]
    for bad in ({"spans": []}, {"spans": [{"start": 5, "end": 5}]}, {"spans": [{"start": 0, "end": 9999}]},
                {"spans": [{"start": 0, "end": 4}, {"start": 2, "end": 6}]}, {}):
        r = api("ops").post(f"/api/v1/reports/{rid}/mask", json=bad)
        assert r.status_code == 422, bad
        validate_response("maskReportText", 422, r.json())
    r = api("merchant1").post(f"/api/v1/reports/{rid}/mask", json={"spans": [{"start": 0, "end": 1}]})
    assert r.status_code == 403
    validate_response("maskReportText", 403, r.json())


# ---- API-20 reply-draft 404 / 429 ----------------------------------------------
def test_api20_draft_404_and_anon(api):
    r = api("duty").post(f"/api/v1/reports/{NOPE}/reply-draft")
    assert r.status_code == 404
    validate_response("createReplyDraft", 404, r.json())
    r = api(None).post(f"/api/v1/reports/{NOPE}/reply-draft")
    assert r.status_code == 401


@pytest.mark.lockout
def test_api20_draft_429_per_user(api, qr):
    """1분 10회(사용자별, 인스턴스 메모리). ops 계정으로(당번 시연을 막지 않게). 유료 초안 최대 10번."""
    b = new_report(qr, "가게 앞 소음 시험")
    rid = report_id(b["public_code"])
    codes = []
    fresh_window(60, 40)  # 1분 창: 초안 12번(약 25초)이 한 창 안에 들게
    for _ in range(12):
        r = api("ops").post(f"/api/v1/reports/{rid}/reply-draft")
        codes.append(r.status_code)
        if r.status_code == 429:
            validate_response("createReplyDraft", 429, r.json())
            break
    assert 429 in codes, codes


# ---- API-22 escalate ----------------------------------------------------------
def test_api22_escalate_ok_409_422_403_and_gu_sees(api, qr):
    """[D-12][G-01][G-02][R-14] 인계 → 자치구 목록·알림, 주민 화면 '자치구 인계'."""
    b = new_report(qr, "매일 밤 가게 앞 소음이 계속돼요. 자치구에서 봐 주세요")
    rid = report_id(b["public_code"])
    r = api("merchant1").post(f"/api/v1/reports/{rid}/escalate", json={"reason": "x"})
    assert r.status_code == 403
    validate_response("escalateReport", 403, r.json())
    r = api("duty").post(f"/api/v1/reports/{rid}/escalate", json={})
    assert r.status_code == 422
    r = api("duty").post(f"/api/v1/reports/{rid}/escalate", json={"reason": "QA 인계 시험"})
    assert r.status_code == 200, r.text[:200]
    validate_response("escalateReport", 200, r.json())
    assert r.json()["status"] == "escalated"
    r = api("duty").post(f"/api/v1/reports/{rid}/escalate", json={"reason": "again"})
    assert r.status_code == 409
    validate_response("escalateReport", 409, r.json())
    # 자치구: 목록(done 탭)에 보이고, 알림이 온다(G-02)
    items = api("gu").get("/api/v1/reports?tab=done&limit=200").json()["items"]
    assert b["public_code"] in [i["public_code"] for i in items]
    n = api("gu").get("/api/v1/notifications").json()["items"]
    assert any(x["public_code"] == b["public_code"] and x["kind"] == "escalated" for x in n)
    s = Api().get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}").json()
    assert s["status"] == "escalated" and any(t["kind"] == "escalated" for t in s["timeline"])


# ---- API-23 hide --------------------------------------------------------------
def test_api23_hide_ok_409_422_403_and_removed(api, qr):
    """[D-11][R-14] 숨김 → 목록에서 빠지고 removed_ids, 숨긴 신고에는 회신 불가."""
    b = new_report(qr, "광고 광고 광고 테스트 스팸 글")
    rid = report_id(b["public_code"])
    since = api("ops").get("/api/v1/reports?limit=1").json()["server_time"]
    for role in ("merchant1", "gu"):
        r = api(role).post(f"/api/v1/reports/{rid}/hide", json={"reason": "test"})
        assert r.status_code == 403, role
        validate_response("hideReport", 403, r.json())
    r = api("duty").post(f"/api/v1/reports/{rid}/hide", json={"reason": "junk"})
    assert r.status_code == 422
    r = api("duty").post(f"/api/v1/reports/{rid}/hide", json={"reason": "test", "memo": "QA 숨김 시험"})
    assert r.status_code == 200, r.text[:200]
    validate_response("hideReport", 200, r.json())
    assert r.json()["status"] == "hidden"
    r = api("duty").post(f"/api/v1/reports/{rid}/hide", json={"reason": "test"})
    assert r.status_code == 409
    validate_response("hideReport", 409, r.json())
    lst = api("ops").get("/api/v1/reports", params={"since": since, "limit": 200}).json()
    assert rid in lst["removed_ids"]
    assert b["public_code"] not in [i["public_code"] for i in lst["items"]]
    s = Api().get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}")
    assert s.status_code == 200 and s.json()["status"] == "hidden"
    # 숨긴 신고에는 회신 불가
    r = api("duty").post(f"/api/v1/reports/{rid}/reply", json={"text": "숨긴 신고에 보내는 회신입니다.", "kind": "progress"})
    assert r.status_code == 409


def test_api14_db_counts_match_detail(api, solo):
    """상세의 사건 기록 수 = DB report_events 수."""
    d = api("ops").get(f"/api/v1/reports/{solo['id']}").json()
    n = sql("select count(*)::int as n from app.report_events where report_id = %s", (solo["id"],))[0]["n"]
    assert len(d["events"]) == n
