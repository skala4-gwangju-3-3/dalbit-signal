"""공개 경로(API-02~09) + 주민 신고 흐름 기본. 운영 주소."""
from __future__ import annotations

import uuid

from conftest import Api, area_ids_db, fresh_window, new_report, sql, validate_response

BAD_TOKEN = "0" * 32


# ---- API-02 getPublicConfig ---------------------------------------------------
def test_api02_config_ok(api):
    r = api(None).get("/api/v1/public/config")
    assert r.status_code == 200
    validate_response("getPublicConfig", 200, r.json())
    b = r.json()
    assert b["emergency_numbers"] == ["112", "119"]
    assert b["text_max"] == 500
    assert "public" in r.headers.get("cache-control", "")


# ---- API-03 getPublicZone -----------------------------------------------------
def test_api03_zone_ok_sets_device_cookie(qr):
    """[R-01] 구역 조회. 쿠키를 심는 응답은 캐시하지 않는다. CDN 캐시 적중(HIT) 응답에는 Set-Cookie가 없다(운영 실측)
    → 기기 쿠키는 첫 접수(201)에서도 심어야 한다(test_api04_new_device_gets_cookie_on_create)."""
    c = Api()
    r = c.get(f"/api/v1/public/zones/{qr}")
    assert r.status_code == 200
    validate_response("getPublicZone", 200, r.json())
    assert r.json()["zone_id"] == "SS-2"
    if r.headers.get("x-vercel-cache") != "HIT":
        assert "dalbit_did" in r.headers.get("set-cookie", "")
        assert "no-store" in r.headers.get("cache-control", "")
    else:
        assert "set-cookie" not in r.headers, "CDN 캐시 응답에 남의 기기 쿠키가 실리면 안 된다"


def test_api04_new_device_gets_cookie_on_create(qr):
    """[R-07] 쿠키 없는 새 기기가 바로 접수해도 201 응답에 기기 쿠키(dalbit_did)가 실린다 → 기기 한도가 첫 접수부터 센다."""
    c = Api()
    r = c.post("/api/v1/public/reports", json={"qr_token": qr, "text": "[QA시험] 새 기기 쿠키 시험: 소음이 커요", "lang": "ko"},
               headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 201, r.text[:200]
    from conftest import CREATED
    CREATED.append(r.json()["public_code"])
    sc = r.headers.get("set-cookie", "")
    assert "dalbit_did=" in sc and "httponly" in sc.lower(), "201 응답에 기기 쿠키가 없다"


def test_api03_zone_invalid_qr_404(api):
    for bad in ("short", "not-a-real-token-xx", "bad%20token!!"):
        r = api(None).get(f"/api/v1/public/zones/{bad}")
        assert r.status_code == 404, bad
        validate_response("getPublicZone", 404, r.json())
        assert r.json()["code"] == "INVALID_QR"


# ---- API-04 createReport ------------------------------------------------------
def test_api04_create_ok_and_idempotent_replay(qr):
    c = Api()
    c.get(f"/api/v1/public/zones/{qr}")
    key = str(uuid.uuid4())
    b = new_report(qr, "가게 앞 골목에 쓰레기가 쌓였어요. 치워 주세요.", client=c, key=key)
    validate_response("createReport", 201, b)
    assert b["status_path"] == f"/s/{b['public_code']}?t={b['status_token']}"
    # 같은 키·같은 본문 → 200 + 같은 번호
    r = c.post("/api/v1/public/reports", json={"qr_token": qr, "text": "[QA시험] 가게 앞 골목에 쓰레기가 쌓였어요. 치워 주세요.", "lang": "ko"},
               headers={"Idempotency-Key": key})
    assert r.status_code == 200, r.text[:200]
    validate_response("createReport", 200, r.json())
    assert r.json()["public_code"] == b["public_code"]
    # 같은 키·다른 본문 → 409 IDEMPOTENCY_MISMATCH
    r = c.post("/api/v1/public/reports", json={"qr_token": qr, "text": "[QA시험] 전혀 다른 내용", "lang": "ko"}, headers={"Idempotency-Key": key})
    assert r.status_code == 409
    validate_response("createReport", 409, r.json())
    assert r.json()["code"] == "IDEMPOTENCY_MISMATCH"


def test_api04_create_validation_422(qr):
    """[R-05] 빈 글·501자·없는 언어·모르는 칸·공백만·요청 키 없음 → 422."""
    c = Api()
    good = {"qr_token": qr, "text": "[QA시험] 검증", "lang": "ko"}
    cases = [
        ({**good, "text": ""}, {"Idempotency-Key": str(uuid.uuid4())}),
        ({**good, "text": "가" * 501}, {"Idempotency-Key": str(uuid.uuid4())}),
        ({**good, "lang": "fr"}, {"Idempotency-Key": str(uuid.uuid4())}),
        ({**good, "extra": 1}, {"Idempotency-Key": str(uuid.uuid4())}),
        ({**good, "text": "   \n  "}, {"Idempotency-Key": str(uuid.uuid4())}),  # 공백만 → 정규화 뒤 빈 글
        (good, {}),  # Idempotency-Key 없음
        (good, {"Idempotency-Key": "not-a-uuid"}),
    ]
    for body, headers in cases:
        r = c.post("/api/v1/public/reports", json=body, headers=headers)
        assert r.status_code == 422, (body, headers, r.status_code, r.text[:200])
        validate_response("createReport", 422, r.json())
        assert r.json()["code"] == "VALIDATION_FAILED"


def test_api04_create_invalid_qr_404():
    r = Api().post("/api/v1/public/reports", json={"qr_token": "zzzzzzzzzzzzzzzz", "text": "[QA시험] x", "lang": "ko"},
                   headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 404
    validate_response("createReport", 404, r.json())
    assert r.json()["code"] == "INVALID_QR"


def test_api04_create_emergency_and_pii_mask(qr, api):
    """[R-08][D-10] 안전 낱말 → 긴급 안내(112·119), 전화번호는 저장 전에 가려진다."""
    b = new_report(qr, "가게 앞에서 싸움이 났어요. 제 번호 010-2345-6789 로 연락 주세요.")
    assert b["emergency_notice"] is True
    rid = sql("select id from app.reports where public_code = %s", (b["public_code"],))[0]["id"]
    d = api("duty").get(f"/api/v1/reports/{rid}").json()
    assert "2345-6789" not in (d["text_masked"] or ""), "직원 화면 글에 전화번호가 남아 있다"
    assert d["urgency"] == "urgent"
    # DB에도 원문 번호가 없다
    assert "2345-6789" not in sql("select text_masked from app.reports where id = %s", (rid,))[0]["text_masked"]


def test_api04_create_device_429(qr):
    """[R-07] 기기 쿠키 하나로 10분 한도(현재 프로필 device_10m)를 넘기면 429 + Retry-After."""
    prof = sql("select value from app.settings where key = 'rate_limit'")[0]["value"]
    limit = int(prof[prof["profile"]]["device_10m"])
    c = Api()
    c.get(f"/api/v1/public/zones/{qr}")
    got = []
    for i in range(limit + 1):
        r = c.post("/api/v1/public/reports", json={"qr_token": qr, "text": f"[QA시험] 기기 한도 시험 {i} 소음이 커요", "lang": "ko"},
                   headers={"Idempotency-Key": str(uuid.uuid4())})
        got.append(r.status_code)
        if r.status_code == 201:
            from conftest import CREATED
            CREATED.append(r.json()["public_code"])
        if r.status_code == 429:
            validate_response("createReport", 429, r.json())
            assert int(r.headers["retry-after"]) > 0
            # 명세 3-5: 429에는 Retry-After, RateLimit-Limit, RateLimit-Remaining
            assert r.headers.get("ratelimit-limit") and r.headers.get("ratelimit-remaining") == "0", dict(r.headers)
            break
    assert got[-1] == 429 and got.count(201) == limit, got


# ---- API-05 classifyReport ----------------------------------------------------
def test_api05_classify_ok_and_404(qr):
    b = new_report(qr, "밤늦게 가게 앞 음악 소리가 너무 커요")
    c = Api()
    r = c.post(f"/api/v1/public/reports/{b['public_code']}/classify?t={b['status_token']}")
    assert r.status_code == 204, r.text[:200]
    for path in (f"/api/v1/public/reports/{b['public_code']}/classify?t={BAD_TOKEN}",
                 f"/api/v1/public/reports/{b['public_code']}/classify",
                 f"/api/v1/public/reports/SS2-ZZZZ/classify?t={b['status_token']}"):
        r = c.post(path)
        assert r.status_code == 404, path
        validate_response("classifyReport", 404, r.json())


# ---- API-06 getPublicReport ---------------------------------------------------
def test_api06_status_ok_etag_and_no_text(qr):
    b = new_report(qr, "입간판이 길을 막고 있어요. 전화 010-3456-7890")
    c = Api()
    r = c.get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}")
    assert r.status_code == 200
    validate_response("getPublicReport", 200, r.json())
    j = r.json()
    assert j["status"] in ("received", "assigned") and j["step"] == "received"
    assert [s["key"] for s in j["steps"]] == ["received", "acked", "resolved", "replied"]
    assert "text_masked" not in r.text and "3456" not in r.text and "입간판" not in r.text
    assert j["feedback_allowed"] is False
    et = r.headers.get("etag")
    assert et
    r2 = c.get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}", headers={"If-None-Match": et})
    assert r2.status_code == 304


def test_api06_status_wrong_token_404(qr):
    b = new_report(qr, "흡연 연기가 들어와요")
    c = Api()
    for path in (f"/api/v1/public/reports/{b['public_code']}?t={BAD_TOKEN}", f"/api/v1/public/reports/{b['public_code']}",
                 f"/api/v1/public/reports/{b['public_code']}?t=xyz", "/api/v1/public/reports/NOPE?t=" + b["status_token"]):
        r = c.get(path)
        assert r.status_code == 404, path
        validate_response("getPublicReport", 404, r.json())


def test_api06_status_device_429(qr):
    """[R-11] 같은 기기 쿠키로 1분 60회 넘게 조회하면 429. 명세 3-5: GET 한도는 함수 인스턴스 메모리라 운영(인스턴스 여러 개)에서는
    429가 안 날 수도 있다 → 운영에서는 '5xx 없음 + 429가 나면 모양이 맞음'을 보고, 한도 계산 자체는 아래 단위 시험이 본다."""
    b = new_report(qr, "쓰레기 냄새가 나요")
    c = Api()
    c.get(f"/api/v1/public/zones/{qr}")
    import conftest

    old = conftest.GAP_S
    conftest.GAP_S = 0.05  # 짧은 묶음(약 5초)만. 운영 부하가 아니라 한도 확인용
    try:
        codes = []
        for _ in range(75):
            r = c.get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}")
            codes.append(r.status_code)
            if r.status_code == 429:
                validate_response("getPublicReport", 429, r.json())
                break
    finally:
        conftest.GAP_S = old
    assert set(codes) <= {200, 304, 429}, codes
    print(f"\n[API-06] 75회 조회 중 429 {codes.count(429)}번(인스턴스 메모리 한도, 명세 3-5)")


def test_api06_mem_limiter_unit():
    """메모리 한도 계산(app.core.ratelimit.mem_hit): 60번까지 허용, 61번째 거절 + retry_after 1~60초."""
    import uuid as _u

    from app.core.ratelimit import mem_hit

    key = f"qa:{_u.uuid4()}"
    res = [mem_hit(key, 60, 60) for _ in range(61)]
    if not res[-1][0] or res[0][1] != 0:  # 창 경계(매분 0초)에 걸리면 한 번 더
        key = f"qa:{_u.uuid4()}"
        res = [mem_hit(key, 60, 60) for _ in range(61)]
    assert all(ok for ok, _ in res[:60]) and res[60][0] is False and 1 <= res[60][1] <= 60


# ---- API-07 sendFeedback ------------------------------------------------------
def test_api07_feedback_before_reply_409_and_422_404(qr):
    b = new_report(qr, "가게 앞 테이블이 길을 막아요")
    c = Api()
    base = f"/api/v1/public/reports/{b['public_code']}/feedback"
    r = c.post(f"{base}?t={b['status_token']}", json={"score": 5})
    assert r.status_code == 409
    validate_response("sendFeedback", 409, r.json())
    for bad in ({"score": 0}, {"score": 6}, {"score": 4.5}, {"score": "다섯"}, {}, {"score": 5, "x": 1}):
        r = c.post(f"{base}?t={b['status_token']}", json=bad)
        assert r.status_code == 422, bad
        validate_response("sendFeedback", 422, r.json())
    r = c.post(f"{base}?t={BAD_TOKEN}", json={"score": 5})
    assert r.status_code == 404
    validate_response("sendFeedback", 404, r.json())


def test_api07_feedback_device_429(qr):
    """[R-13] 만족도 POST 한도(기기 10분 10). 명세 3-5: POST 한도는 DB(여러 인스턴스에서 정확)."""
    b = new_report(qr, "밤에 소음이 계속돼요")
    c = Api()
    c.get(f"/api/v1/public/zones/{qr}")
    fresh_window(600, 30)  # 11번(약 7초)이 한 창 안에 들게
    codes = [c.post(f"/api/v1/public/reports/{b['public_code']}/feedback?t={b['status_token']}", json={"score": 4}).status_code for _ in range(11)]
    assert codes[:10] == [409] * 10 and codes[10] == 429, codes


# ---- API-08 getPublicSignal ---------------------------------------------------
def test_api08_public_signal_ok_and_404(api):
    for area in area_ids_db():  # 운영 상권 전부(P8: 5곳)
        r = api(None).get(f"/api/v1/public/signal?area={area}")
        assert r.status_code == 200, area
        validate_response("getPublicSignal", 200, r.json())
    r = api(None).get("/api/v1/public/signal?area=gangnam")
    assert r.status_code == 404
    validate_response("getPublicSignal", 404, r.json())
    r = api(None).get("/api/v1/public/signal")
    assert r.status_code == 422, "area 없음은 입력 오류여야 한다"


# ---- API-09 getDataSources ----------------------------------------------------
def test_api09_data_sources_ok_and_synthetic_count_matches_db(api):
    r = api(None).get("/api/v1/public/data-sources")
    assert r.status_code == 200
    validate_response("getDataSources", 200, r.json())
    db_n = sql("select count(*)::int as n from app.reports where is_synthetic and archived_at is null")[0]["n"]
    assert r.json()["synthetic_report_count"] == db_n
    assert len(r.json()["sources"]) >= 3


def test_api04_zone_not_accepting_409(api):
    """[R-03] 신고를 받지 않는 구역 → 409. 시연에 안 쓰는 건대 구역 하나를 잠깐 닫았다가 바로 연다."""
    z = sql("select id, qr_token from app.zones where area_id = 'kondae' and accepting order by id limit 1")
    assert z, "열린 건대 구역이 없다"
    zid, tok = z[0]["id"], z[0]["qr_token"]
    sql("update app.zones set accepting = false where id = %s", (zid,))
    try:
        r = Api().post("/api/v1/public/reports", json={"qr_token": tok, "text": "[QA시험] 닫힌 구역", "lang": "ko"},
                       headers={"Idempotency-Key": str(uuid.uuid4())})
        assert r.status_code == 409, r.text[:200]
        validate_response("createReport", 409, r.json())
        zr = Api().get(f"/api/v1/public/zones/{tok}")
        assert zr.status_code == 200 and zr.json()["accepting"] is False
    finally:
        sql("update app.zones set accepting = true where id = %s", (zid,))
