import os

os.environ.setdefault("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/x")  # 접속하지 않는 시험용 가짜 주소

from fastapi.testclient import TestClient

from app.main import app


def test_zone_bad_token_is_404_without_db():
    with TestClient(app) as c:
        r = c.get("/api/v1/public/zones/!!")
        assert r.status_code == 404 and r.json()["code"] == "INVALID_QR"


def test_post_without_secret_is_404():
    with TestClient(app) as c:
        r = c.post("/api/v1/public/reports", json={"qr_token": "abcdefgh12", "text": "x", "lang": "ko"})
        assert r.status_code == 404
