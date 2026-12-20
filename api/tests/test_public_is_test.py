"""공개 접수의 시험 표식(is_test) — QB-03/AI-3. 글 머리말 [QA시험]만으로는 표식이 켜지지 않고, 내부 비밀(X-Internal-Secret)을 가진 호출만 켠다."""
from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.main import app
from tests.conftest import needs_db, session_dsn

SECRET = os.environ.get("INTERNAL_CRON_SECRET", "")


def _post(text: str, headers: dict[str, str] | None = None) -> str:
    with psycopg.connect(session_dsn(), row_factory=dict_row) as c:
        qr = c.execute("select qr_token from app.zones where id = 'SS-2'").fetchone()["qr_token"]
    with TestClient(app) as cl:
        r = cl.post("/api/v1/public/reports", json={"qr_token": qr, "text": text, "lang": "ko"}, headers={"Idempotency-Key": str(uuid.uuid4()), **(headers or {})})
    assert r.status_code == 201, r.text
    return r.json()["public_code"]


def _flag(code: str) -> bool:
    with psycopg.connect(session_dsn()) as c:
        return c.execute("select is_test from app.reports where public_code = %s", (code,)).fetchone()[0]  # type: ignore[index]


@needs_db
def test_public_submission_cannot_turn_on_is_test_with_a_prefix(created_reports):
    code = _post("[QA시험] 시민이 글 머리말만 단 접수")
    created_reports.append(code)
    with psycopg.connect(session_dsn()) as c:  # created_reports 가 끝에 is_test 를 켜므로, 그 전의 값을 바로 본다
        assert c.execute("select is_test from app.reports where public_code = %s", (code,)).fetchone()[0] is False  # type: ignore[index]


@needs_db
def test_public_submission_with_wrong_secret_stays_normal(created_reports):
    code = _post("[QA시험] 틀린 비밀", {"X-Internal-Secret": "wrong-secret-value"})
    created_reports.append(code)
    assert _flag(code) is False


@needs_db
@pytest.mark.skipif(not SECRET, reason="INTERNAL_CRON_SECRET 이 없어 인증된 시험 접수 경로를 건너뜀")
def test_authenticated_qa_submission_is_marked_test(created_reports):
    code = _post("[QA시험] 인증된 시험 접수", {"X-Internal-Secret": SECRET})
    created_reports.append(code)
    assert _flag(code) is True
    # 비밀이 맞아도 글 머리말이 없으면(실제 글) 표식을 켜지 않는다
    code2 = _post("그냥 실제처럼 쓴 글", {"X-Internal-Secret": SECRET})
    created_reports.append(code2)
    assert _flag(code2) is False
