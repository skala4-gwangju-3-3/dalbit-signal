"""Fable 재검토(R1) api 갈래, 코드·계약: R1R-05(팀 쿠키 길이) · R1R-09(푸시 계약·접수 설명) · R1R-11(재전송 한도).
R1R-08(로그인 환불)은 test_fa_core.py, R1R-06(/ops/status)은 test_flow.py 에 있다. 로컬 DB 가 필요한 시험은 needs_db."""
from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

from app.core import ratelimit
from app.core.http import team_cookie_ok
from tests.conftest import needs_db, session_dsn

REPO = Path(__file__).resolve().parents[2]


# ---- R1R-05 --------------------------------------------------------------------------------------
@pytest.mark.parametrize("n", [13, 100, 4301, 5000])
def test_team_cookie_very_long_expiry_is_false_not_500(n):
    assert team_cookie_ok("9" * n + ".x") is False


def test_team_cookie_valid_still_accepted():
    from app.core.http import sign_team_cookie

    assert team_cookie_ok(sign_team_cookie()) is True


# ---- R1R-09 --------------------------------------------------------------------------------------
def test_push_dispatch_full_path_response_matches_contract(monkeypatch):
    """발송 응답(마지막 반환)이 계약 PushDispatchResult 와 맞는다. transient 를 계약이 모르면 additionalProperties:false 로 실패."""
    from app.domain.push import service
    from tests.contract import validate_response

    class Cur:
        def __init__(self, rows):
            self.rows = rows

        async def fetchall(self):
            return self.rows

    class Conn:
        async def execute(self, sql, prm=None):
            if sql is service.CLAIM_N:
                return Cur([{"id": 1}])
            return Cur([])

    class Tx:
        async def __aenter__(self):
            return Conn()

        async def __aexit__(self, *a):
            return False

    async def enabled():
        return True

    async def send(msgs, k, deadline):
        return {7: "transient", 8: "ok"}

    async def apply(conn, results):
        return {"ok": 1, "gone": 0, "fail": 0, "transient": 1}

    monkeypatch.setattr(service, "enabled", enabled)
    monkeypatch.setattr(service, "keys", lambda: object())
    monkeypatch.setattr(service.db, "tx", lambda: Tx())
    monkeypatch.setattr(service, "send_messages", send)
    monkeypatch.setattr(service, "apply_results", apply)
    out = asyncio.run(service.dispatch(None))
    assert out["transient"] == 1
    validate_response("internalPushDispatch", 200, out)


def test_createreport_description_matches_replay_before_limit_order():
    import yaml

    spec = yaml.safe_load((REPO / "contracts" / "openapi.yaml").read_text(encoding="utf-8"))
    desc = spec["paths"]["/api/v1/public/reports"]["post"]["description"]
    assert desc.index("처음 응답 재전송") < desc.rindex("→ 새 접수 속도 제한"), desc  # 재전송은 새 접수 한도 앞(A-18)


# ---- R1R-11 --------------------------------------------------------------------------------------
def _fixed_minute(monkeypatch):
    base = time.time() - (time.time() % 60) + 5  # 창 경계를 넘지 않게 시계를 고정
    monkeypatch.setattr(ratelimit, "time", SimpleNamespace(time=lambda: base))


@needs_db
def test_replay_has_its_own_loose_limit_and_does_not_use_the_intake_limit(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.routers import public_reports

    async def lim(request, did=None):
        return [("zz-fb:lim", 600, 5)], "normal"

    monkeypatch.setattr(public_reports, "report_limits", lim)
    _fixed_minute(monkeypatch)
    ratelimit._mem.clear()
    with psycopg.connect(session_dsn()) as conn:
        qr = conn.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()[0]  # type: ignore[index]
    key = str(uuid.uuid4())
    codes: list[str] = []
    try:
        with TestClient(app) as c:
            def post(text: str = "[QA시험] 재전송 한도 시험") -> Any:
                return c.post("/api/v1/public/reports", json={"qr_token": qr, "text": text, "lang": "ko"}, headers={"Idempotency-Key": key})

            first = post()
            assert first.status_code == 201, first.text
            codes.append(first.json()["public_code"])
            for i in range(30):
                r = post()
                assert r.status_code == 200, (i, r.status_code, r.text)  # 정상 재시도는 막히지 않는다
            r = post()
            assert r.status_code == 429, r.text  # 31번째
            assert r.headers.get("retry-after")
            with psycopg.connect(session_dsn()) as conn:
                n = conn.execute("select count from app.rate_limits where key = 'zz-fb:lim'").fetchone()[0]  # type: ignore[index]
            assert n == 1, "재전송은 새 접수 한도(DB)를 쓰지 않는다"
    finally:
        with psycopg.connect(session_dsn(), autocommit=True) as conn:
            conn.execute("delete from app.rate_limits where key = 'zz-fb:lim'")
            if codes:
                conn.execute("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", (codes,))
        ratelimit._mem.clear()
