"""운영 주소 스모크 시험(주요 엔드포인트 + 계약 스키마 검증 + 지연). 평균 1건/초 이하로만 보낸다(Vercel 공정 사용).

사용: cd api && uv run python -m tests.smoke_prod --base https://dalbit-signal.vercel.app [--local-db-cleanup]
- 비밀(.env, demo_accounts.env)은 파일에서 읽고 값을 찍지 않는다.
- 접수한 신고는 끝에 DB에서 is_test 표시 + 보관 처리한다(삭제하지 않음).
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
import uuid
from typing import Any

import httpx
import psycopg

from tests import conftest  # 비밀 파일을 환경 변수로 올린다(값 출력 없음)
from tests.contract import validate_response

CSRF = {"X-Requested-With": "dalbit-web"}
timings: dict[str, list[float]] = {}
fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.c = httpx.Client(timeout=30, headers={"User-Agent": "dalbit-smoke/1"})
        self.last = 0.0

    def call(self, label: str, method: str, path: str, cookie: str | None = None, **kw: Any) -> httpx.Response:
        wait = 1.0 - (time.time() - self.last)  # 평균 1건/초 이하
        if wait > 0:
            time.sleep(wait)
        headers = dict(kw.pop("headers", {}) or {})
        if cookie:
            headers["Cookie"] = f"dalbit_session={cookie}"
            headers.update(CSRF)
        t = time.perf_counter()
        r = self.c.request(method, self.base + path, headers=headers, **kw)
        timings.setdefault(label, []).append((time.perf_counter() - t) * 1000)
        self.last = time.time()
        return r


def login(api: Api, key: str) -> str:
    r = api.call("login", "POST", "/api/v1/auth/login", json={"email": os.environ[f"DEMO_EMAIL_{key}"], "password": os.environ[f"DEMO_PASSWORD_{key}"]}, headers=CSRF)
    check(f"login {key}", r.status_code == 200, f"HTTP {r.status_code}")
    validate_response("login", r.status_code, r.json()) if r.status_code == 200 else None
    c = r.cookies.get("dalbit_session")
    assert c, "세션 쿠키 없음"
    api.c.cookies.clear()
    return c


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://dalbit-signal.vercel.app")
    ap.add_argument("--no-cleanup", action="store_true")
    a = ap.parse_args()
    api = Api(a.base)
    codes: list[str] = []
    with psycopg.connect(conftest.session_dsn()) as conn:
        qr = conn.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()[0]  # type: ignore[index]

    r = api.call("health", "GET", "/api/health")
    check("health 200 + 계약", r.status_code == 200, r.text[:100])
    validate_response("getHealth", r.status_code, r.json())
    print("   x-vercel-id:", r.headers.get("x-vercel-id", "")[:30], "| checks:", r.json().get("checks"))
    for label, path, op in (("config", "/api/v1/public/config", "getPublicConfig"), ("data-sources", "/api/v1/public/data-sources", "getDataSources")):
        r = api.call(label, "GET", path)
        check(f"{label} 200", r.status_code == 200)
        validate_response(op, r.status_code, r.json())
    r = api.call("zone", "GET", f"/api/v1/public/zones/{qr}")
    check("zone 200", r.status_code == 200)
    validate_response("getPublicZone", r.status_code, r.json())
    check("zone 잘못된 QR 404", api.call("zone_bad", "GET", "/api/v1/public/zones/not-a-real-token-xx").status_code == 404)

    for area in ("seongsu-cafe", "kondae"):
        r = api.call("public_signal", "GET", f"/api/v1/public/signal?area={area}")
        check(f"public signal {area}", r.status_code == 200, r.text[:100])
        if r.status_code == 200:
            validate_response("getPublicSignal", 200, r.json())

    # 신고 접수 → 내 신고 → classify
    key = str(uuid.uuid4())
    body = {"qr_token": qr, "text": "스모크 시험: 가게 앞 쓰레기가 쌓여서 냄새가 나요. 연락처 010-9999-8888", "lang": "ko"}
    r = api.call("create_report", "POST", "/api/v1/public/reports", json=body, headers={"Idempotency-Key": key})
    check("접수 201", r.status_code == 201, r.text[:100])
    validate_response("createReport", r.status_code, r.json())
    code, tok = r.json()["public_code"], r.json()["status_token"]
    codes.append(code)
    r2 = api.call("create_report_replay", "POST", "/api/v1/public/reports", json=body, headers={"Idempotency-Key": key})
    check("같은 키 → 200·같은 번호", r2.status_code == 200 and r2.json()["public_code"] == code)
    r = api.call("classify", "POST", f"/api/v1/public/reports/{code}/classify?t={tok}")
    check("classify 204", r.status_code == 204, f"HTTP {r.status_code}")
    r = api.call("status", "GET", f"/api/v1/public/reports/{code}?t={tok}")
    check("내 민원 200", r.status_code == 200)
    validate_response("getPublicReport", r.status_code, r.json())
    check("토큰 틀리면 404", api.call("status_bad", "GET", f"/api/v1/public/reports/{code}?t={'0' * 32}").status_code == 404)
    check("접수 본문에 개인정보 없음(상태 응답에 글이 없다)", "text_masked" not in r.text and "9999" not in r.text)

    # 직원 흐름
    merchant, duty, ops, gu = (login(api, k) for k in ("merchant1", "duty", "ops", "gu"))
    r = api.call("reports_list", "GET", "/api/v1/reports?limit=200", cookie=merchant)
    check("가게 목록 200", r.status_code == 200)
    validate_response("listReports", r.status_code, r.json())
    items = {i["public_code"]: i["id"] for i in r.json()["items"]}
    check("접수한 민원이 가게 목록에 있다", code in items)
    rid = items.get(code)
    if rid:
        r = api.call("ack", "POST", f"/api/v1/reports/{rid}/ack", cookie=merchant)
        check("열람 200", r.status_code == 200, r.text[:100])
        validate_response("ackReport", r.status_code, r.json())
        r = api.call("resolve", "POST", f"/api/v1/reports/{rid}/resolve", cookie=merchant, json={"code": "cleaned", "memo": "수거 완료"})
        check("조치 200", r.status_code == 200, r.text[:100])
        r = api.call("reply_draft", "POST", f"/api/v1/reports/{rid}/reply-draft", cookie=duty)
        check("회신 초안 200", r.status_code == 200, r.text[:100])
        validate_response("createReplyDraft", r.status_code, r.json())
        print("   초안 source:", r.json().get("source"), "latency_ms:", r.json().get("latency_ms"))
        bad = api.call("reply_bad", "POST", f"/api/v1/reports/{rid}/reply", cookie=duty, json={"text": "문의는 010-1234-5678 로 주세요", "kind": "final"})
        check("전화번호 든 회신 422", bad.status_code == 422 and bad.json().get("code") == "REPLY_REJECTED")
        r = api.call("reply", "POST", f"/api/v1/reports/{rid}/reply", cookie=duty, json={"text": "민원을 내 주셔서 고맙습니다. 쓰레기를 수거했습니다.", "kind": "final"})
        check("회신 승인 200", r.status_code == 200, r.text[:100])
        validate_response("approveReply", r.status_code, r.json())
        r = api.call("status", "GET", f"/api/v1/public/reports/{code}?t={tok}")
        check("민원인 화면에 회신", r.status_code == 200 and r.json()["reply"] is not None and r.json()["step"] == "replied")
        r = api.call("detail", "GET", f"/api/v1/reports/{rid}", cookie=duty)
        validate_response("getReport", r.status_code, r.json())
    check("가게는 지표 403", api.call("metrics_403", "GET", "/api/v1/metrics/summary", cookie=merchant).status_code == 403)
    check("지자체는 열람 403", rid is not None and api.call("gu_ack", "POST", f"/api/v1/reports/{rid}/ack", cookie=gu).status_code == 403)
    for label, path, cookie, op in (
        ("me", "/api/v1/me", merchant, "getMe"),
        ("notifications", "/api/v1/notifications", duty, "listNotifications"),
        ("metrics", "/api/v1/metrics/summary", duty, "getMetricsSummary"),
        ("ops_status", "/api/v1/ops/status", ops, "getOpsStatus"),
        ("areas", "/api/v1/areas", merchant, "listAreas"),
        ("signals", "/api/v1/signals?area=seongsu-cafe", duty, "getSignalBoard"),
        ("compare", "/api/v1/signals/compare?area=seongsu-cafe&date=2026-12-16", duty, "getSignalCompare"),
        ("actions", "/api/v1/actions", merchant, "listActions"),
    ):
        r = api.call(label, "GET", path, cookie=cookie)
        ok = r.status_code in (200, 404)  # compare 는 예보가 없으면 404 가 계약상 가능
        check(f"{label} {r.status_code}", ok, r.text[:100])
        if r.status_code in (200, 404):
            validate_response(op, r.status_code, r.json())
    check("ops 만 ops/status(duty 403)", api.call("ops_403", "GET", "/api/v1/ops/status", cookie=duty).status_code == 403)
    check("로그인 없이 목록 401", api.call("noauth", "GET", "/api/v1/reports").status_code == 401)
    check("내부 경로 비밀 없이 401", api.call("internal_noauth", "POST", "/api/internal/reports/classify-pending").status_code == 401)
    sec = os.environ.get("INTERNAL_CRON_SECRET", "")
    r = api.call("internal_classify", "POST", "/api/internal/reports/classify-pending", headers={"X-Internal-Secret": sec})
    check("내부 classify-pending 200", r.status_code == 200, r.text[:100])
    validate_response("internalClassifyPending", r.status_code, r.json())
    check("demo/reset 은 가게에 404", api.call("demo_404", "POST", "/api/v1/demo/reset", cookie=merchant).status_code == 404)

    print("\n지연(ms, 클라이언트 측정·서울 → icn1):")
    print(f"{'경로':<24}{'n':>4}{'p50':>8}{'p95':>8}{'max':>8}")
    for k, v in timings.items():
        v2 = sorted(v)
        p95 = v2[min(len(v2) - 1, int(0.95 * len(v2)))]
        print(f"{k:<24}{len(v):>4}{statistics.median(v):>8.0f}{p95:>8.0f}{max(v):>8.0f}")

    if codes and not a.no_cleanup:
        with psycopg.connect(conftest.session_dsn()) as conn:
            conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where public_code = any(%s))", (codes,))
            conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))
        print("정리: 시험 민원", len(codes), "건 is_test·보관 처리")
    print("\n결과:", "실패 " + str(len(fails)) + "건 " + ", ".join(fails) if fails else "모두 통과")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
