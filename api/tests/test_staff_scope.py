"""QB-02 / S-01: 직원(당번·자치구)은 맡은 상권 밖 민원을 목록·상세·처리 어디서도 못 본다. 운영(ops)은 전체. (로컬 DB, needs_db)

시연 계정의 area_ids 를 시험 안에서만 바꾼다(auth.load_profile 을 감싼다). conftest 는 건드리지 않는다.
"""
from __future__ import annotations

import uuid

import psycopg
import pytest

from app.core import auth
from tests.conftest import needs_db, session_dsn
from tests.test_flow import As, _login, client, post_report  # noqa: F401

pytestmark = needs_db

SS_ZONE, KD_ZONE = "SS-2", "KD-1"
SS_AREA, KD_AREA = "seongsu-cafe", "kondae"


@pytest.fixture(scope="module")
def duty_login(client):  # noqa: F811
    return _login(client, "duty")


@pytest.fixture(scope="module")
def ops_login(client):  # noqa: F811
    return _login(client, "ops")


@pytest.fixture(scope="module")
def gu_login(client):  # noqa: F811
    return _login(client, "gu")


@pytest.fixture()
def seongsu_only(monkeypatch):
    """당번·자치구 프로필의 area_ids 를 성수 하나로(ops 는 그대로)."""
    real = auth.load_profile

    async def patched(user_id: str):
        prof = await real(user_id)
        if prof is not None and prof["role"] in ("duty", "gu"):
            prof = {**prof, "area_ids": [SS_AREA]}
        return prof

    monkeypatch.setattr(auth, "load_profile", patched)


@pytest.fixture()
def no_area(monkeypatch):
    real = auth.load_profile

    async def patched(user_id: str):
        prof = await real(user_id)
        if prof is not None and prof["role"] in ("duty", "gu"):
            prof = {**prof, "area_ids": []}
        return prof

    monkeypatch.setattr(auth, "load_profile", patched)


def _make(client, zone: str, text: str, created_reports) -> str:  # noqa: F811
    client.cookies.clear()
    with psycopg.connect(session_dsn(), autocommit=True) as conn:  # 쿠키 없는 접수는 같은 IP 10분 20건 한도(S-04)라, 쿠키를 비우는 이 시험은 한도 키를 치운다
        conn.execute("delete from app.rate_limits where key like 'newdev%%'")
    r = post_report(client, zone, text)
    assert r.status_code == 201, r.text
    code = r.json()["public_code"]
    created_reports.append(code)
    with psycopg.connect(session_dsn()) as conn:
        return str(conn.execute("select id from app.reports where public_code = %s", (code,)).fetchone()[0])  # type: ignore[index]


def _status(rid: str) -> str:
    with psycopg.connect(session_dsn()) as conn:
        return conn.execute("select status::text from app.reports where id = %s", (rid,)).fetchone()[0]  # type: ignore[index]


@pytest.fixture()
def pair(client, created_reports):  # noqa: F811
    tag = uuid.uuid4().hex[:6]
    ss = _make(client, SS_ZONE, f"성수 가게 앞 음악 소리가 커요 {tag}", created_reports)
    kd = _make(client, KD_ZONE, f"건대 가게 앞 음악 소리가 커요 {tag}", created_reports)
    return ss, kd


def _ids(resp) -> set[str]:
    assert resp.status_code == 200, resp.text
    return {i["id"] for i in resp.json()["items"]}


def test_duty_list_excludes_other_area(duty_login, seongsu_only, pair):
    ss, kd = pair
    ids = _ids(duty_login.get("/api/v1/reports?limit=200"))
    assert ss in ids and kd not in ids
    areas = {i["area_id"] for i in duty_login.get("/api/v1/reports?limit=200").json()["items"]}
    assert areas <= {SS_AREA}


def test_duty_counts_only_own_area(duty_login, ops_login, seongsu_only, pair):
    c_duty = duty_login.get("/api/v1/reports?limit=1").json()["counts"]["all"]
    c_ops = ops_login.get("/api/v1/reports?limit=1").json()["counts"]["all"]
    assert c_duty < c_ops  # 건대 신고 때문에 운영 쪽이 더 많다


def test_duty_detail_other_area_is_404_own_is_200(duty_login, seongsu_only, pair):
    ss, kd = pair
    assert duty_login.get(f"/api/v1/reports/{ss}").status_code == 200
    r = duty_login.get(f"/api/v1/reports/{kd}")
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"  # 403 이 아니라 404: 있는지도 알려 주지 않는다


def test_duty_cannot_ack_other_area_but_can_own(duty_login, seongsu_only, pair):
    ss, kd = pair
    assert duty_login.post(f"/api/v1/reports/{kd}/ack").status_code == 404
    assert _status(kd) != "acked"
    r = duty_login.post(f"/api/v1/reports/{ss}/ack")
    assert r.status_code == 200 and _status(ss) == "acked"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("resolve", {"code": "cleaned"}),
        ("undo", {"event_id": 1}),
        ("reassign", {"category": "noise", "reason": "시험"}),
        ("mask", {"spans": [{"start": 0, "end": 1}]}),
        ("reply-draft", None),
        ("reply", {"text": "안녕하세요 확인하겠습니다", "kind": "progress"}),
        ("escalate", {"reason": "시험"}),
        ("hide", {"reason": "test"}),
    ],
)
def test_duty_other_area_write_paths_are_404(duty_login, ops_login, seongsu_only, pair, path, body):
    _, kd = pair
    before = _status(kd)
    r = duty_login.post(f"/api/v1/reports/{kd}/{path}", **({"json": body} if body is not None else {}))
    assert r.status_code == 404, (path, r.status_code, r.text)
    assert _status(kd) == before


def test_gu_is_limited_by_area_too(gu_login, seongsu_only, pair):
    ss, kd = pair
    ids = _ids(gu_login.get("/api/v1/reports?limit=200"))
    assert ss in ids and kd not in ids
    assert gu_login.get(f"/api/v1/reports/{kd}").status_code == 404


def test_empty_area_ids_sees_nothing(duty_login, no_area, pair):
    ss, kd = pair
    assert _ids(duty_login.get("/api/v1/reports?limit=200")).isdisjoint({ss, kd})
    assert duty_login.get(f"/api/v1/reports/{ss}").status_code == 404


def test_ops_sees_and_acts_on_both(ops_login, seongsu_only, pair):
    ss, kd = pair
    ids = _ids(ops_login.get("/api/v1/reports?limit=200"))
    assert ss in ids and kd in ids
    assert ops_login.get(f"/api/v1/reports/{kd}").status_code == 200
    assert ops_login.post(f"/api/v1/reports/{kd}/ack").status_code == 200
    assert ops_login.post(f"/api/v1/reports/{ss}/ack").status_code == 200


def test_removed_ids_respect_area(duty_login, seongsu_only, pair):
    ss, kd = pair
    # since 로 부르면 지워진 신고 목록(removed_ids)도 같은 범위로 나온다
    r = duty_login.get("/api/v1/reports?since=2000-01-01T00:00:00Z&limit=1")
    assert r.status_code == 200
    assert kd not in set(r.json()["removed_ids"])
