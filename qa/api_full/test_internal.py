"""내부 경로(API-39~41): X-Internal-Secret 없으면 401, 맞으면 200. 수집은 파일 자료(sdot)만 한 번."""
from __future__ import annotations

import os

from conftest import Api, validate_response

ROUTES = (
    ("/api/internal/collect", "internalCollect", {"sources": ["sdot"]}),
    ("/api/internal/signals/recompute", "internalRecomputeSignals", {"run": "live"}),
    ("/api/internal/reports/classify-pending", "internalClassifyPending", None),
)


def test_api39_40_41_internal_401_without_or_wrong_secret():
    for path, op, body in ROUTES:
        for headers in ({}, {"X-Internal-Secret": "wrong-secret-value"}):
            r = Api().post(path, json=body, headers=headers)
            assert r.status_code == 401, (path, headers.keys())
            validate_response(op, 401, r.json())


def test_api39_collect_sdot_ok():
    r = Api().post("/api/internal/collect", json={"sources": ["sdot"]}, headers={"X-Internal-Secret": os.environ["INTERNAL_CRON_SECRET"]})
    assert r.status_code == 200, r.text[:200]
    validate_response("internalCollect", 200, r.json())
    r = Api().post("/api/internal/collect", json={"sources": ["nope"]}, headers={"X-Internal-Secret": os.environ["INTERNAL_CRON_SECRET"]})
    assert r.status_code == 422


def test_api40_recompute_live_ok():
    r = Api().post("/api/internal/signals/recompute", json={"run": "live"}, headers={"X-Internal-Secret": os.environ["INTERNAL_CRON_SECRET"]})
    assert r.status_code in (200, 409), r.text[:200]
    validate_response("internalRecomputeSignals", r.status_code, r.json())
    r = Api().post("/api/internal/signals/recompute", json={"run": "hourly"}, headers={"X-Internal-Secret": os.environ["INTERNAL_CRON_SECRET"]})
    assert r.status_code == 422


def test_api41_classify_pending_ok():
    r = Api().post("/api/internal/reports/classify-pending", headers={"X-Internal-Secret": os.environ["INTERNAL_CRON_SECRET"]})
    assert r.status_code == 200, r.text[:200]
    validate_response("internalClassifyPending", 200, r.json())
