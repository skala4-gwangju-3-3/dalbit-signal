"""DB 없이 도는 단위 시험: 토큰·속도 제한·기한 상태·합성 자료 결정성·오류 형식."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core import errors, http, ratelimit
from app.domain.demo import synthetic
from app.domain.reports.view import deadline, tab_sql
from app.routers.ops import freshness
from app.routers.public import scale_poll
from app.routers.staff_reports import poll_after_ms
from tests.contract import validate_schema


def test_status_token_is_deterministic_and_checked():
    t = http.status_token("SS2-K7QM")
    assert t == http.status_token("SS2-K7QM") and len(t) == 32 and int(t, 16) >= 0
    assert http.token_ok("SS2-K7QM", t) and not http.token_ok("SS2-K7QM", "0" * 32) and not http.token_ok("SS2-K7QN", t)


def test_team_cookie_signature():
    c = http.sign_team_cookie()
    assert http.team_cookie_ok(c)
    exp, sig = c.split(".")
    assert not http.team_cookie_ok(f"{exp}.{'0' * len(sig)}") and not http.team_cookie_ok(None) and not http.team_cookie_ok("1.x")
    assert not http.team_cookie_ok(f"1.{http.hmac_hex('TEAM_DEVICE_SIGNING_SECRET', 'team.1', 32)}")  # 만료


def test_memory_bucket_blocks_after_limit_and_reports_retry():
    key = "t:" + http.status_token("unit")
    results = [ratelimit.mem_hit(key, 3, 60) for _ in range(5)]
    assert [r[0] for r in results] == [True, True, True, False, False]
    assert 1 <= results[3][1] <= 60


def test_deadline_states():
    created = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    due = created + timedelta(minutes=100)
    assert deadline(created, due, None, 3000)["state"] == "ok"
    assert deadline(created, due, None, 1000)["state"] == "warn"  # 남은 시간 < 기한 길이의 20%(20분=1200초)
    assert deadline(created, due, None, -5)["state"] == "overdue"
    assert deadline(created, due, created + timedelta(minutes=5), 1000)["state"] == "done"


def test_tab_sql_covers_all_tabs():
    for t in ("review", "open", "awaiting_reply", "done", "all"):
        assert isinstance(tab_sql(t), str)
    assert "needs_review" in tab_sql("review")


def test_synthetic_rows_are_fixed_and_valid():
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    a, b = synthetic.build_rows(now), synthetic.build_rows(now)
    assert a == b and len(a) == 120
    assert len({r["code"] for r in a}) == 120
    assert all(now - timedelta(days=15) < r["created"] < now for r in a)
    import re

    assert all(re.match(r"^(SS|KD)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$", r["code"]) for r in a)
    assert {r["status"] for r in a} <= {"replied", "escalated"}  # 진행 중 상태가 없어야 기한 알림이 생기지 않는다


def test_freshness_rules():
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    assert freshness("ppltn", now - timedelta(minutes=3), 0, "live", now) == "fresh"
    assert freshness("ppltn", now - timedelta(minutes=11), 0, "live", now) == "stale"
    assert freshness("ppltn", now - timedelta(minutes=1), 2, "live", now) == "stale"
    assert freshness("ppltn", None, 0, "live", now) == "missing"
    assert freshness("ppltn", now - timedelta(minutes=1), 0, "replay", now) == "replay"


def test_poll_scale_applies_multiplier():
    poll = {"reporter_ms": 3000, "reporter_slow_ms": 15000, "staff_ms": 3000, "ops_ms": 5000, "signal_ms": 60000}
    assert scale_poll(poll, 2)["reporter_ms"] == 6000 and scale_poll(poll, 0.5)["reporter_ms"] == 3000


def test_staff_poll_interval_by_role():
    poll = {"staff_ms": 3000, "ops_ms": 5000}
    assert [poll_after_ms(poll, r) for r in ("merchant", "duty", "ops", "gu")] == [3000, 3000, 5000, 5000]
    assert poll_after_ms({"staff_ms": 3000, "ops_ms": 5000, "scale": 2}, "ops") == 10000
    assert poll_after_ms({"staff_ms": 3000, "ops_ms": 5000, "scale": 0.5}, "duty") == 3000  # 1 미만 배율은 무시
    assert poll_after_ms({}, "gu") == 5000 and poll_after_ms({}, "merchant") == 3000  # 설정이 비어도 기본값


class Body(BaseModel):
    text: str = Field(min_length=1, max_length=5)


def test_error_format_matches_contract_and_hides_internals():
    app = FastAPI()
    errors.install(app)

    @app.post("/v")
    def v(b: Body) -> dict:
        return {}

    @app.get("/boom")
    def boom() -> dict:
        raise RuntimeError("secret internal detail /etc/passwd")

    @app.get("/api")
    def teapot() -> dict:
        raise errors.ApiError(429, "RATE_LIMITED", retry_after_s=7)

    c = TestClient(app, raise_server_exceptions=False)
    r = c.post("/v", json={"text": "너무너무긴글자"})
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_FAILED" and r.json()["fields"][0] == {"field": "text", "reason": "too_long"}
    validate_schema("Error", r.json())
    r = c.post("/v", json={})
    assert r.json()["fields"][0]["reason"] == "required"
    r = c.get("/boom")
    assert r.status_code == 500 and r.json()["code"] == "INTERNAL" and "passwd" not in r.text
    validate_schema("Error", r.json())
    r = c.get("/api")
    assert r.status_code == 429 and r.headers["retry-after"] == "7" and r.json()["retry_after_s"] == 7
    validate_schema("Error", r.json())
    r = c.get("/nope")
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"


def _status_row(**kw):  # noqa: ANN003, ANN202
    t0 = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    row = {
        "public_code": "SS2-K7QM", "zone_name": "성수 2", "status": "assigned", "eff_status": "assigned", "created_at": t0,
        "acked_at": None, "resolved_at": None, "replied_at": None, "escalated_at": None, "hidden_at": None,
        "reply_due_at": t0 + timedelta(hours=24), "emergency_notice": False, "feedback_score": None, "is_demo_case": False,
        "demo_shift_min": 0, "reply": None, "progress": [], "final_at": None,
    }
    row.update(kw)
    return row


def test_public_status_progress_note_is_not_final_reply():
    """진행 안내(progress)만 받은 신고: replied_at(첫 회신)은 있어도 '회신' 단계·만족도는 아직이다."""
    from app.routers.public_reports import build_public_status

    t1 = datetime(2026, 12, 16, 12, 30, tzinfo=UTC)
    r = _status_row(replied_at=t1, reply={"text": "확인하고 있어요", "lang": "ko", "approved_at": t1.isoformat(), "kind": "progress"},
                    progress=[{"at": t1.isoformat(), "kind": "progress"}])
    s = build_public_status(r, {}, t1)
    assert s["step"] == "received" and s["steps"][3]["done_at"] is None and s["feedback_allowed"] is False
    assert [x["kind"] for x in s["timeline"]] == ["received", "progress_note"]
    validate_schema("PublicReportStatus", {**s, "server_time": http.iso(t1)})
    t2 = t1 + timedelta(hours=1)
    f = build_public_status({**r, "status": "replied", "eff_status": "replied", "acked_at": t1, "resolved_at": t1, "final_at": t2,
                             "reply": {"text": "정리했습니다", "lang": "ko", "approved_at": t2.isoformat(), "kind": "final"}}, {}, t2)
    assert f["step"] == "replied" and f["steps"][3]["done_at"] == http.iso(t2) and f["feedback_allowed"] is True


def test_public_status_poll_interval_by_status():
    """replied·hidden은 멈추고, escalated는 인계 뒤 최종 회신을 위해 느린 주기로 계속 묻는다."""
    from app.routers.public_reports import build_public_status

    t = datetime(2026, 12, 16, 12, 1, tzinfo=UTC)  # 접수 1분 뒤: 느린 주기 전환 전
    poll = {"reporter_ms": 3000, "reporter_slow_ms": 15000}
    got = {s: build_public_status(_status_row(status=s, eff_status=s), poll, t)["poll_after_ms"] for s in ("received", "escalated", "replied", "hidden")}
    assert got == {"received": 3000, "escalated": 15000, "replied": 0, "hidden": 0}
    assert build_public_status(_status_row(status="escalated", eff_status="escalated"), {**poll, "scale": 2}, t)["poll_after_ms"] == 30000


def test_rate_limit_headers_on_429():
    assert ratelimit.rl_headers(10) == {"RateLimit-Limit": "10", "RateLimit-Remaining": "0"}


def test_prod_reset_guard_detects_remote_db(monkeypatch):
    """원격(운영) DB를 가리키면 시연 초기화 시험을 건너뛴다. localhost면 돈다."""
    from tests import conftest as c

    monkeypatch.setattr(c, "HAVE_DB", True)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@aws-0-ap-northeast-2.pooler.supabase.com:6543/postgres")
    assert c.targets_prod_db() is True
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:54322/postgres")
    assert c.targets_prod_db() is False
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("SUPABASE_POOLER_HOST", "aws-0-ap-northeast-2.pooler.supabase.com")
    assert c.targets_prod_db() is True
    assert "ALLOW_PROD_RESET=1" in c.prod_reset.kwargs["reason"]
