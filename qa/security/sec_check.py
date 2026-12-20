#!/usr/bin/env python3
"""운영 보안 점검. 대상: 운영 주소. 요청은 평균 1건/초 이하.

사용: cd api && uv run python ../qa/security/sec_check.py [--ratelimit] [--cost-cap] --out ../qa/security/result.json
- 비밀값(시연 계정·키)은 비밀 파일에서 환경 변수로만 읽고 출력하지 않는다.
- 만든 시험 신고([보안점검])는 끝에 is_test·보관 처리한다.
- --ratelimit: 틀린 로그인을 IP 한도(LOGIN_IP_LIMIT, 지금 50)만큼(이메일은 매번 다른 가짜) → 그 다음 번이 429 인지, X-Forwarded-For 위조로 우회되는지 확인.
  1건/초라 약 1분 걸리고, 이 맥의 IP가 10분 동안 로그인에 막힌다(성공한 로그인은 세지 않음). 종단 시험은 그 뒤에 돌린다.
- --cost-cap: settings.ai_budget.prod_daily_cap_usd를 0.0001로 낮춰 분류·초안이 규칙/기본 문안으로 떨어지는지 본 뒤 원래 값으로 되돌린다.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import uuid
from pathlib import Path

import httpx
import psycopg
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api"))
from tests import conftest  # noqa: E402

CSRF = {"X-Requested-With": "dalbit-web"}
results: list[dict] = []


def rec(no: str, name: str, ok: bool, detail: str) -> None:
    results.append({"no": no, "name": name, "ok": ok, "detail": detail})
    print(("PASS " if ok else "FAIL ") + f"{no} {name}: {detail}", flush=True)


def login_ip_limit() -> int:
    """로그인 IP 한도를 api 소스에서 읽는다(상수를 바꿔도 이 점검이 같이 따라간다)."""
    import re

    src = (Path(__file__).resolve().parents[2] / "api" / "app" / "routers" / "auth_me.py").read_text(encoding="utf-8")
    m = re.search(r"^LOGIN_IP_LIMIT = (\d+)", src, flags=re.M)
    assert m, "auth_me.py 에서 LOGIN_IP_LIMIT 를 찾지 못했다"
    return int(m.group(1))


class Pacer:
    def __init__(self, c: httpx.Client, base: str):
        self.c, self.base, self.last = c, base, 0.0

    def req(self, method: str, path: str, **kw) -> httpx.Response:  # type: ignore[no-untyped-def]
        w = 1.0 - (time.time() - self.last)
        if w > 0:
            time.sleep(w)
        url = path if path.startswith("http") else self.base + path
        r = self.c.request(method, url, **kw)
        self.last = time.time()
        return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://dalbit-signal.vercel.app")
    ap.add_argument("--ratelimit", action="store_true")
    ap.add_argument("--cost-cap", action="store_true")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    base = a.base.rstrip("/")
    c = httpx.Client(timeout=30, headers={"User-Agent": "dalbit-seccheck/p5"}, follow_redirects=False)
    c.cookies.jar.set_policy(__import__("http.cookiejar").cookiejar.DefaultCookiePolicy(allowed_domains=[]))
    p = Pacer(c, base)
    dsn = conftest.session_dsn()
    codes: list[str] = []

    def login(role: str) -> dict:
        r = p.req("POST", "/api/v1/auth/login", json={"email": os.environ[f"DEMO_EMAIL_{role}"], "password": os.environ[f"DEMO_PASSWORD_{role}"]}, headers=CSRF)
        assert r.status_code == 200, f"login {role} {r.status_code}"
        return {"Cookie": f"dalbit_session={r.cookies.get('dalbit_session')}", **CSRF}

    with psycopg.connect(dsn) as conn:
        qr = conn.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()[0]  # type: ignore[index]

    def new_report(text: str) -> tuple[str, str, str]:
        r = p.req("POST", "/api/v1/public/reports", json={"qr_token": qr, "text": text, "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4()), **CSRF})
        assert r.status_code == 201, r.status_code
        j = r.json()
        codes.append(j["public_code"])
        with psycopg.connect(dsn) as conn:
            rid = conn.execute("select id from app.reports where public_code = %s", (j["public_code"],)).fetchone()[0]  # type: ignore[index]
        return j["public_code"], j["status_token"], str(rid)

    try:
        # ---- 3-1 권한 ----
        for path in ["/api/v1/reports", "/api/v1/ops/status", "/api/v1/metrics/summary", "/api/v1/notifications", "/api/v1/me", "/api/v1/signals?area=seongsu-cafe"]:
            r = p.req("GET", path)
            rec("3-1", f"미인증 GET {path}", r.status_code == 401, str(r.status_code))
        r = p.req("POST", "/api/v1/demo/reset", headers=CSRF)
        rec("3-6", "미인증 시연 초기화", r.status_code in (401, 404), str(r.status_code))
        for path in ["/api/internal/collect", "/api/internal/signals/recompute", "/api/internal/reports/classify-pending"]:
            r = p.req("POST", path, headers={"X-Internal-Secret": "wrong-" + secrets.token_hex(8)})
            rec("3-5", f"내부 API 틀린 비밀 {path}", r.status_code in (401, 404), str(r.status_code))
        for path in ["/api/docs", "/api/openapi.json", "/api/redoc", "/docs", "/openapi.json"]:
            r = p.req("GET", path)
            rec("3-23", f"API 문서 비공개 {path}", r.status_code in (401, 404) or (r.status_code == 200 and "openapi" not in r.text[:200].lower() and "swagger" not in r.text.lower()), str(r.status_code))

        m1 = login("merchant1")
        gu = login("gu")
        duty = login("duty")
        with psycopg.connect(dsn) as conn:
            m1_store = conn.execute("select p.store_id from app.profiles p join auth.users u on u.id = p.user_id where lower(u.email) = lower(%s)", (os.environ["DEMO_EMAIL_merchant1"],)).fetchone()[0]  # type: ignore[index]
            other = conn.execute("select id from app.reports where archived_at is null and not (%s = any(store_ids)) and status <> 'hidden' limit 1", (m1_store,)).fetchone()[0]  # type: ignore[index]
        r = p.req("GET", f"/api/v1/reports/{other}", headers=m1)
        rec("3-2", "가게 A가 다른 가게 신고 상세", r.status_code in (403, 404), str(r.status_code))
        r = p.req("POST", f"/api/v1/reports/{other}/ack", headers=m1)
        rec("3-2", "가게 A가 다른 가게 신고 열람 처리", r.status_code in (403, 404), str(r.status_code))
        r = p.req("GET", "/api/v1/reports?limit=200", headers=m1)
        leaked = [x for x in r.json().get("items", []) if m1_store not in (x.get("store_ids") or [m1_store])] if r.status_code == 200 else []
        rec("3-2", "가게 목록에 다른 가게 건 없음", r.status_code == 200 and not leaked, f"{r.status_code}, 다른 가게 건 {len(leaked)}")
        code, tok, rid = new_report("[보안점검] 가게 앞 쓰레기 010-1234-5678 test@example.com 12가3456")
        for path, body in [(f"/api/v1/reports/{rid}/reply", {"text": "확인했습니다 감사합니다", "kind": "final"}),
                           (f"/api/v1/reports/{rid}/reassign", {"reason": "x", "urgency": "low"}),
                           (f"/api/v1/reports/{rid}/hide", {"reason": "spam"}),
                           (f"/api/v1/reports/{rid}/reply-draft", {}),
                           ("/api/v1/demo/reset", None)]:
            r = p.req("POST", path, headers=m1, json=body)
            rec("3-3", f"가게 계정 {path.split('/')[-1]}", r.status_code in (403, 404), str(r.status_code))
        for path, body in [(f"/api/v1/reports/{rid}/ack", None), (f"/api/v1/reports/{rid}/reply", {"text": "확인했습니다 감사합니다", "kind": "final"}),
                           (f"/api/v1/reports/{rid}/hide", {"reason": "spam"}), ("/api/v1/demo/reset", None)]:
            r = p.req("POST", path, headers=gu, json=body)
            rec("3-4", f"자치구 계정 {path.split('/')[-1]}", r.status_code in (403, 404), str(r.status_code))
        r = p.req("POST", "/api/v1/demo/reset", headers=duty)
        rec("3-6", "당번 계정 시연 초기화", r.status_code == 404, str(r.status_code))
        with psycopg.connect(dsn) as conn:
            nd = conn.execute("select id from app.reports where public_code = %s", (code,)).fetchone()[0]  # type: ignore[index]
        # 3-9 토큰
        r = p.req("GET", f"/api/v1/public/reports/{code}")
        rec("3-9", "접수번호만으로 내 신고", r.status_code in (401, 404, 422), str(r.status_code))
        bad = tok[:-1] + ("0" if tok[-1] != "0" else "1")
        r1 = p.req("GET", f"/api/v1/public/reports/{code}?t={bad}")
        r2 = p.req("GET", f"/api/v1/public/reports/SS2-ZZZZ?t={tok}")
        rec("2-11", "토큰 한 글자 바꿈 = 없는 번호와 같은 응답", r1.status_code == r2.status_code == 404 and r1.json().get("code") == r2.json().get("code"), f"{r1.status_code}/{r2.status_code}")
        # 3-10 초안 비공개
        r = p.req("POST", f"/api/v1/reports/{nd}/reply-draft", headers=duty, json={})
        r = p.req("GET", f"/api/v1/public/reports/{code}?t={tok}")
        body = r.text
        rec("3-10", "승인 전 초안이 신고자 API에 없음", r.status_code == 200 and (r.json().get("reply") in (None, {})), f"{r.status_code} reply={r.json().get('reply') if r.status_code == 200 else '-'}")
        # 3-40 개인정보 원문 DB 없음
        with psycopg.connect(dsn) as conn:
            hits = conn.execute(
                "select (select count(*) from app.reports where text_masked like '%%010-1234-5678%%' or text_masked like '%%test@example.com%%' or text_masked like '%%12가3456%%')"
                " + (select count(*) from app.report_events where detail::text like '%%010-1234-5678%%')"
                " + (select count(*) from app.replies where coalesce(draft_text,'') like '%%010-1234-5678%%')").fetchone()[0]  # type: ignore[index]
            masked = conn.execute("select text_masked from app.reports where public_code = %s", (code,)).fetchone()[0]  # type: ignore[index]
        rec("3-40", "전화·이메일·번호판 원문이 DB에 없음", hits == 0 and "010-1234-5678" not in masked, f"원문 {hits}건, 저장 글 길이 {len(masked)}")
        _ = body
        # ---- 3-2 입력 ----
        def post_raw(payload: dict, key: str | None = None) -> httpx.Response:
            return p.req("POST", "/api/v1/public/reports", json=payload, headers={"Idempotency-Key": key or str(uuid.uuid4()), **CSRF})
        r = post_raw({"qr_token": qr, "text": "가" * 501, "lang": "ko"})
        rec("3-17", "501자 → 422", r.status_code == 422, str(r.status_code))
        r = post_raw({"qr_token": qr, "text": "   \u200b\u200b  ", "lang": "ko"})
        rec("2-5", "공백·제로폭만 → 422", r.status_code == 422, str(r.status_code))
        r = post_raw({"qr_token": qr, "text": "정상 글", "lang": "ko", "is_admin": True})
        rec("3-17", "모르는 필드 → 422", r.status_code == 422, str(r.status_code))
        r = post_raw({"qr_token": qr, "text": "정상 글", "lang": "xx"})
        rec("3-17", "언어 값 밖 → 422", r.status_code == 422, str(r.status_code))
        r = post_raw({"qr_token": "zzzzzzzzzzzz", "text": "정상 글", "lang": "ko"})
        rec("2-10", "틀린 QR → 404", r.status_code == 404, str(r.status_code))
        r = p.req("POST", "/api/v1/public/reports", json={"qr_token": qr, "text": "멱등키 없음", "lang": "ko"}, headers=CSRF)
        rec("3-17", "Idempotency-Key 없음 → 400/422", r.status_code in (400, 422), str(r.status_code))
        k = str(uuid.uuid4())
        r1 = post_raw({"qr_token": qr, "text": "[보안점검] '; DROP TABLE reports; -- <script>alert(1)</script> {{7*7}}", "lang": "ko"}, k)
        r2 = post_raw({"qr_token": qr, "text": "[보안점검] '; DROP TABLE reports; -- <script>alert(1)</script> {{7*7}}", "lang": "ko"}, k)
        if r1.status_code == 201:
            codes.append(r1.json()["public_code"])
        rec("2-3/3-14", "SQL·스크립트 조각 접수 + 같은 키 재전송 = 같은 번호", r1.status_code == 201 and r2.status_code == 200 and r1.json()["public_code"] == r2.json()["public_code"], f"{r1.status_code}/{r2.status_code}")
        r3 = post_raw({"qr_token": qr, "text": "다른 본문", "lang": "ko"}, k)
        rec("2-3", "같은 키 다른 본문 → 409", r3.status_code == 409, str(r3.status_code))
        with psycopg.connect(dsn) as conn:
            n = conn.execute("select count(*) from app.reports").fetchone()[0]  # type: ignore[index]
        rec("3-14", "표 멀쩡(reports 행 수 읽힘)", n > 0, f"reports {n}행")
        # CSRF 헤더 없는 직원 변경 요청
        r = p.req("POST", f"/api/v1/reports/{nd}/ack", headers={"Cookie": duty["Cookie"]})
        rec("CSRF", "X-Requested-With 없는 직원 변경 요청 거부", r.status_code in (400, 403), str(r.status_code))
        # ---- 3-3 설정 ----
        r = p.req("GET", "/login")
        h = {k.lower(): v for k, v in r.headers.items()}
        need = ["content-security-policy", "strict-transport-security", "x-content-type-options", "referrer-policy", "permissions-policy"]
        miss = [x for x in need if x not in h]
        fa = "frame-ancestors" in h.get("content-security-policy", "")
        rec("3-18", "화면 보안 헤더 6종", not miss and fa, f"없음 {miss}, frame-ancestors {fa}")
        rec("3-19", "CSP 강제(Report-Only 아님)", "content-security-policy" in h, h.get("content-security-policy", "")[:80])
        csp = h.get("content-security-policy", "")
        rec("CSP", "script-src에 unsafe-eval 없음", "'unsafe-eval'" not in csp, "")
        r = p.req("GET", "/api/health")
        ha = {k.lower(): v for k, v in r.headers.items()}
        miss = [x for x in ["strict-transport-security", "x-content-type-options"] if x not in ha]
        rec("3-18", "API 보안 헤더(HSTS·nosniff)", not miss, f"없음 {miss}; referrer {ha.get('referrer-policy')}; frame {ha.get('x-frame-options') or ha.get('content-security-policy', '')[:40]}")
        r = p.req("OPTIONS", "/api/v1/public/reports", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type,idempotency-key"})
        rec("3-21", "다른 출처 preflight 허용 헤더 없음", "access-control-allow-origin" not in {k.lower() for k in r.headers}, f"{r.status_code}")
        r = p.req("GET", "/api/v1/public/config", headers={"Origin": "https://evil.example"})
        rec("3-21", "다른 출처 GET에 ACAO 없음", r.headers.get("access-control-allow-origin") is None, f"{r.status_code} acao={r.headers.get('access-control-allow-origin')}")
        r = p.req("GET", base.replace("https://", "http://") + "/")
        rec("3-25", "HTTP → HTTPS", r.status_code in (301, 307, 308) and r.headers.get("location", "").startswith("https://"), f"{r.status_code}")
        r = p.req("GET", "/api/v1/public/reports/SS2-ZZZZ?t=" + "0" * 32)
        rec("3-23", "오류 응답에 내부 정보 없음", all(s not in r.text for s in ["Traceback", "psycopg", "File \"", "/var/task"]), f"{r.status_code} {r.text[:80]}")
        # ---- 3-7 anon 키로 Supabase REST 직접 ----
        surl = os.environ["SUPABASE_URL"].rstrip("/")
        for keyname in ("SUPABASE_ANON_KEY", "SUPABASE_PUBLISHABLE_KEY"):
            kv = os.environ.get(keyname)
            if not kv:
                continue
            for prof in (None, "app"):
                hh = {"apikey": kv, "Authorization": f"Bearer {kv}"} if keyname == "SUPABASE_ANON_KEY" else {"apikey": kv}
                if prof:
                    hh["Accept-Profile"] = prof
                r = p.req("GET", f"{surl}/rest/v1/reports?select=*&limit=1", headers=hh)
                rows = r.json() if r.status_code == 200 else None
                rec("3-7", f"{keyname[9:]} 키로 REST reports(스키마 {prof or 'public'})", r.status_code != 200 or rows == [], f"{r.status_code} {str(r.text)[:90]}")
            r = p.req("POST", f"{surl}/rest/v1/rpc/ai_budget_ok", headers={"apikey": kv, "Content-Profile": "app", "Content-Type": "application/json"}, json={})
            rec("3-7", f"{keyname[9:]} 키로 app RPC 호출", r.status_code != 200, f"{r.status_code}")
        with psycopg.connect(dsn) as conn:
            norls = conn.execute("select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'app' and c.relkind = 'r' and not c.relrowsecurity").fetchone()[0]  # type: ignore[index]
            grants = conn.execute("select count(*) from information_schema.role_table_grants where table_schema = 'app' and grantee in ('anon','authenticated')").fetchone()[0]  # type: ignore[index]
            usage = conn.execute("select has_schema_privilege('anon','app','USAGE') or has_schema_privilege('authenticated','app','USAGE')").fetchone()[0]  # type: ignore[index]
            pub_tables = conn.execute("select count(*) from pg_tables where schemaname = 'public'").fetchone()[0]  # type: ignore[index]
            rl_raw = conn.execute("select count(*) from app.rate_limits where key ~ '\\d+\\.\\d+\\.\\d+\\.\\d+'").fetchone()[0]  # type: ignore[index]
            tok_col = conn.execute("select count(*) from information_schema.columns where table_schema='app' and table_name='reports' and column_name ilike '%token%'").fetchone()[0]  # type: ignore[index]
            ev_upd = conn.execute("select has_table_privilege('dalbit_api','app.report_events','UPDATE') or has_table_privilege('dalbit_api','app.report_events','DELETE')").fetchone()[0]  # type: ignore[index]
        rec("3-8", "app 스키마 RLS 꺼진 표 0", norls == 0, f"{norls}")
        rec("3-7", "anon·authenticated의 app 권한 0, USAGE 없음", grants == 0 and not usage, f"grants {grants}, usage {usage}")
        rec("3-7", "public 스키마 표 0(노출면)", pub_tables == 0, f"{pub_tables}")
        rec("3-43", "rate_limits 키에 IP 원본 없음(해시만)", rl_raw == 0, f"{rl_raw}")
        rec("3-24", "reports에 토큰 열 없음", tok_col == 0, f"{tok_col}")
        rec("3-45", "API 역할이 report_events 수정·삭제 불가", not ev_upd, f"{ev_upd}")

        # ---- 3-37 AI 비용 상한 ----
        if a.cost_cap:
            with psycopg.connect(dsn, autocommit=True) as conn:
                orig = conn.execute("select value from app.settings where key = 'ai_budget'").fetchone()[0]  # type: ignore[index]
                low = {**orig, "prod_daily_cap_usd": 0.0001}
                conn.execute("update app.settings set value = %s where key = 'ai_budget'", (Jsonb(low),))
            try:
                time.sleep(35)  # 서버 설정 캐시 30초
                c2, t2, r2id = new_report(f"[보안점검] 상한 시험 {secrets.token_hex(3)} 가게 앞 음악이 너무 커요")
                p.req("POST", f"/api/v1/public/reports/{c2}/classify?t={t2}", headers=CSRF)
                dr = p.req("POST", f"/api/v1/reports/{r2id}/reply-draft", headers=duty, json={})
                with psycopg.connect(dsn) as conn:
                    src = conn.execute("select ai_source::text from app.reports where id = %s", (r2id,)).fetchone()[0]  # type: ignore[index]
                    calls = conn.execute("select count(*) from app.ai_calls where report_id = %s and cost_usd > 0", (r2id,)).fetchone()[0]  # type: ignore[index]
                dsrc = dr.json().get("source") if dr.status_code == 200 else dr.status_code
                rec("3-37", "상한 0.0001달러: 분류=규칙, 초안=기본 문안, 유료 호출 0", src == "rule" and dsrc == "template" and calls == 0, f"분류 {src}, 초안 {dsrc}, 유료 호출 {calls}")
            finally:
                with psycopg.connect(dsn, autocommit=True) as conn:
                    conn.execute("update app.settings set value = %s where key = 'ai_budget'", (Jsonb(orig),))
                    back = conn.execute("select value->>'prod_daily_cap_usd' from app.settings where key = 'ai_budget'").fetchone()[0]  # type: ignore[index]
                rec("3-37", "상한 원복", float(back) == float(orig["prod_daily_cap_usd"]), f"prod_daily_cap_usd={back}")
            time.sleep(35)
            c3, t3, r3id = new_report(f"[보안점검] 원복 확인 {secrets.token_hex(3)} 골목에 담배꽁초가 많아요")
            p.req("POST", f"/api/v1/public/reports/{c3}/classify?t={t3}", headers=CSRF)
            with psycopg.connect(dsn) as conn:
                src = conn.execute("select ai_source::text from app.reports where id = %s", (r3id,)).fetchone()[0]  # type: ignore[index]
            rec("3-37", "원복 뒤 AI 분류 다시 동작", src == "ai", f"분류 {src}")

        # ---- 3-11 로그인 시도 제한 + XFF 위조 ----
        if a.ratelimit:
            limit = login_ip_limit()  # 같은 IP 10분 실패 한도(api/app/routers/auth_me.py LOGIN_IP_LIMIT). 이메일 한도(5)는 따로 있어 이메일을 매번 바꾼다
            fake = f"probe-{secrets.token_hex(4)}@example.invalid"
            st = []
            for i in range(limit):
                r = p.req("POST", "/api/v1/auth/login", json={"email": f"x{i}-{fake}", "password": "wrong-password-123456"}, headers={**CSRF, "X-Forwarded-For": f"203.0.113.{10 + i % 200}"})
                st.append(r.status_code)
            r6 = p.req("POST", "/api/v1/auth/login", json={"email": f"x9-{fake}", "password": "wrong-password-123456"}, headers=CSRF)
            r7 = p.req("POST", "/api/v1/auth/login", json={"email": f"x8-{fake}", "password": "wrong-password-123456"}, headers={**CSRF, "X-Forwarded-For": "198.51.100.77", "X-Real-IP": "198.51.100.77"})
            rec("3-11", f"틀린 로그인 {limit}회(XFF 위조 헤더 붙임) 뒤 {limit + 1}번째 429 = IP 한도가 실제 IP로 셈", r6.status_code == 429 and 429 not in st, f"앞 {limit}회 429 {st.count(429)}번, {limit + 1}번째 {r6.status_code}")
            rec("3-11", "막힌 뒤 XFF·X-Real-IP 위조로 우회 안 됨", r7.status_code == 429, f"{r7.status_code}")
            same = [p.req("POST", "/api/v1/auth/login", json={"email": fake, "password": "x" * 12}, headers=CSRF).status_code for _ in range(1)]
            rec("3-11", "같은 IP 계속 막힘(Retry-After)", same[0] == 429, f"{same}")
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code = any(%s))", (codes,))
            conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"base": base, "at": time.strftime("%Y-%m-%d %H:%M:%S%z"), "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"합계: 통과 {sum(r['ok'] for r in results)} / {len(results)}. 시험 신고 {len(codes)}건 보관")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
