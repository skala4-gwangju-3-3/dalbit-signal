"""실시간(RT-01~03): 새 신고 → 직원 목록, 규칙 → AI 분류, 회신 승인 → 주민 조회. 잰 값은 출력(-s)·RESULT에 옮긴다."""
from __future__ import annotations

import time

from conftest import Api, new_report, report_id

MEASURED: dict[str, float] = {}


def test_rt01_new_report_visible_to_ops(api, qr):
    since = api("ops").get("/api/v1/reports?limit=1").json()["server_time"]
    t0 = time.perf_counter()
    b = new_report(qr, "실시간 시험: 가게 앞 음악 소리가 커요")
    seen = None
    while time.perf_counter() - t0 < 15:
        j = api("ops").get("/api/v1/reports", params={"since": since, "limit": 200}).json()
        if any(i["public_code"] == b["public_code"] for i in j["items"]):
            seen = (time.perf_counter() - t0) * 1000
            break
    assert seen is not None, "15초 안에 운영 목록에 안 뜸"
    MEASURED["RT-01 접수→운영 목록(ms, API 폴링 0.6초 간격)"] = seen
    print(f"\n[RT-01] 접수→운영 목록 {seen:.0f}ms")
    assert seen < 10000, "명세: 직원 화면 10초 안"


def test_rt02_rule_to_ai_classified(api, qr):
    b = new_report(qr, "실시간 시험: 골목에 쓰레기 봉투가 쌓여서 냄새가 나요")
    t0 = time.perf_counter()
    Api().post(f"/api/v1/public/reports/{b['public_code']}/classify?t={b['status_token']}")  # 접수증 화면이 하는 호출
    rid = report_id(b["public_code"])
    src = "rule"
    while time.perf_counter() - t0 < 10:
        d = api("ops").get(f"/api/v1/reports/{rid}").json()
        src = d["ai_source"]
        if src != "rule":
            break
    ms = (time.perf_counter() - t0) * 1000
    MEASURED["RT-02 classify 호출→ai_source 바뀜(ms)"] = ms
    print(f"\n[RT-02] ai_source={src} {ms:.0f}ms")
    assert src != "rule", "10초 안에 AI 분류가 반영되지 않음(AI 모드·한도 확인)"


def test_rt03_reply_reaches_resident(api, qr):
    b = new_report(qr, "실시간 시험: 가게 앞 테이블이 인도를 막아요")
    rid = report_id(b["public_code"])
    m1, duty = api("merchant1"), api("duty")
    assert m1.post(f"/api/v1/reports/{rid}/ack").status_code == 200
    assert m1.post(f"/api/v1/reports/{rid}/resolve", json={"code": "cleaned"}).status_code == 200
    text = "민원을 내 주셔서 고맙습니다. 가게에서 테이블을 정리했습니다. (실시간 시험)"
    r = duty.post(f"/api/v1/reports/{rid}/reply", json={"text": text, "kind": "final"})
    assert r.status_code == 200, r.text[:200]
    t0 = time.perf_counter()
    c = Api()
    got = None
    while time.perf_counter() - t0 < 8:
        s = c.get(f"/api/v1/public/reports/{b['public_code']}?t={b['status_token']}").json()
        if s.get("reply") and s["reply"]["text"] == text:
            got = (time.perf_counter() - t0) * 1000
            break
    assert got is not None, "8초 안에 주민 조회에 회신이 안 보임"
    MEASURED["RT-03 승인→주민 조회(ms, 서버 기준)"] = got
    print(f"\n[RT-03] 승인→주민 조회 {got:.0f}ms (화면은 poll_after_ms {s['poll_after_ms']} 간격을 더한다)")
