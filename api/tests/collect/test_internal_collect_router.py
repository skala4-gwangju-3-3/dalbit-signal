"""POST /api/internal/collect: 비밀 헤더, 요청 본문 검증, 응답 모양."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "signal"))
from _schema import assert_valid  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.domain.collect import service  # noqa: E402
from app.main import app  # noqa: E402

H = {"X-Internal-Secret": "test-secret-xyz"}


@pytest.fixture
def client(monkeypatch):  # noqa: ANN001, ANN201
    monkeypatch.setenv("INTERNAL_CRON_SECRET", "test-secret-xyz")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:x@127.0.0.1:1/postgres")  # 풀은 첫 사용 때 연결하므로 DB 없이도 뜬다
    seen: list = []

    async def fake_run(sources=None, **kw):  # noqa: ANN001, ANN003, ANN202
        seen.append(sources)
        return {"ok": 4, "failed": 0, "skipped": 1, "took_ms": 12}

    monkeypatch.setattr(service, "run", fake_run)
    with TestClient(app) as c:  # lifespan이 풀을 열지만 접속은 첫 사용 때다(여기서는 쓰지 않음)
        c.seen = seen  # type: ignore[attr-defined]
        yield c


def test_requires_secret(client):
    assert client.post("/api/internal/collect").status_code == 401
    assert client.post("/api/internal/collect", headers={"X-Internal-Secret": "wrong"}).status_code == 401


def test_body_optional_and_schema(client):
    res = client.post("/api/internal/collect", headers=H)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert_valid("CollectResult", res.json())
    res = client.post("/api/internal/collect", headers=H, json={"sources": ["ppltn", "kma"]})
    assert res.status_code == 200 and client.seen == [None, ["ppltn", "kma"]]  # type: ignore[attr-defined]


def test_body_validation(client):
    assert client.post("/api/internal/collect", headers=H, json={"sources": ["nope"]}).status_code == 422
    assert client.post("/api/internal/collect", headers=H, json={"x": 1}).status_code == 422
