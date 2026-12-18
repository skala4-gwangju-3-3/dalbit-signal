"""로그인 없이 쓰는 끝점의 순서 검사. DB 없이 돈다(토큰·출처 확인이 DB 보다 앞).

- 상태 조회·만족도·알림 등록은 토큰 확인이 한도보다 먼저다: 접수번호만 아는 남이 틀린 토큰으로 한도를 채워 진짜 민원인을 막지 못한다.
- 둘러보기 발급은 출처 머리줄이 없으면 403: 다른 사이트의 자동 제출 폼이 직원 세션 쿠키를 덮어쓰지 못한다.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

CODE, BAD = "SS2-7K3M", "0" * 32
SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/x"}


def test_wrong_token_is_404_and_never_counts_toward_limits():
    c = TestClient(app)  # with 없이: DB 풀을 열지 않는다(토큰이 틀리면 DB 까지 가지 않아야 한다). 쿠키 없는 기기 = 접수번호로 센다
    got = [c.get(f"/api/v1/public/reports/{CODE}?t={BAD}").status_code for _ in range(70)]  # 한도 60/분
    fb = [c.post(f"/api/v1/public/reports/{CODE}/feedback?t={BAD}", json={"score": 5}).status_code for _ in range(12)]  # 한도 10/10분
    gone = [c.request("DELETE", f"/api/v1/public/reports/{CODE}/push?t={BAD}", json={"endpoint": SUB["endpoint"]}).status_code for _ in range(12)]
    assert set(got) == {404} and set(fb) == {404} and set(gone) == {404}


def test_guest_login_needs_origin_header():
    c = TestClient(app)
    assert c.post("/api/v1/auth/guest").status_code == 403
    assert c.post("/api/v1/auth/guest", json={"role": "ops"}).status_code == 403
    assert "dalbit_session" not in c.cookies
