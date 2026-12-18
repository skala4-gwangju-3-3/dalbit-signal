"""공통: 보안 헤더(X-07), 시연 배너 스위치(X-09), 구역 경보(O-04)."""
from __future__ import annotations

from conftest import Api, sql, validate_response


def test_api01_security_headers_api_and_pages(api):
    """[X-07] API·화면 보안 헤더, 다른 출처 허용 없음."""
    r = api(None).get("/api/health")
    h = r.headers
    assert h.get("x-content-type-options") == "nosniff"
    assert "max-age=" in h.get("strict-transport-security", "")
    assert "default-src 'none'" in h.get("content-security-policy", "") and "frame-ancestors 'none'" in h["content-security-policy"]
    for path in ("/login", "/about/data"):
        p = Api().get(path)
        assert p.status_code == 200, path
        csp = p.headers.get("content-security-policy", "")
        assert csp and "unsafe-eval" not in csp, (path, csp[:120])
        assert "frame-ancestors 'none'" in csp or p.headers.get("x-frame-options", "").upper() == "DENY", path
        assert p.headers.get("x-content-type-options") == "nosniff", path
        assert "max-age=" in p.headers.get("strict-transport-security", ""), path
    # 다른 출처에서 부르는 사전 요청(CORS)에 허용 헤더를 주지 않는다
    o = Api().call("OPTIONS", "/api/v1/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in o.headers


def test_api02_demo_banner_follows_setting(api):
    """[X-09] 시연 배너 문구는 settings.demo.enabled 일 때만 나가고, 직원 me.demo_mode 와 같다."""
    demo = sql("select value from app.settings where key = 'demo'")[0]["value"]
    cfg = api(None).get("/api/v1/public/config").json()
    validate_response("getPublicConfig", 200, cfg)
    assert (cfg["demo_banner"] is not None) == bool(demo.get("enabled"))
    if demo.get("enabled"):
        # 배너의 가상 신고 건수는 서버가 합성 총수(스위치 켬 167)로 맞춘다. 저장된 문구의 숫자는 달라도 된다.
        norm = lambda t: __import__("re").sub(r"\d+건", "N건", (t or "").replace("가상 신고", "가상 민원"))  # 용어 통일: 서버는 '민원', 저장된 옛 문구는 '신고'
        assert norm(cfg["demo_banner"]) == norm(demo.get("banner"))
    assert api("ops").get("/api/v1/me").json()["demo_mode"] == bool(demo.get("enabled"))


def test_api13_zone_alerts_match_db(api):
    """[O-04] 구역 경보(10분에 n건 이상)는 DB 집계와 같고, 기준 아래면 비어 있다."""
    za = sql("select value from app.settings where key = 'zone_alert'")[0]["value"]
    win, thr = int(za.get("window_min", 10)), int(za.get("threshold", 100))
    j = api("ops").get("/api/v1/reports?limit=1").json()
    db = sql(
        "select r.zone_id, count(*)::int as n from app.reports r where r.created_at > now() - make_interval(mins => %s)"
        " and r.archived_at is null and not r.is_sandbox and not r.is_synthetic group by 1 having count(*) >= %s",
        (win, thr),
    )
    assert sorted((a["zone_id"], a["count_10m"]) for a in j["zone_alerts"]) == sorted((d["zone_id"], d["n"]) for d in db)
    assert all(a["threshold"] == thr for a in j["zone_alerts"])
    m = api("ops").get("/api/v1/metrics/summary").json()
    assert sorted(a["zone_id"] for a in m["zone_alerts"]) == sorted(a["zone_id"] for a in j["zone_alerts"]), "목록과 지표의 경보가 다르다"
