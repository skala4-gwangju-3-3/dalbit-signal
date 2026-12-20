"""12/20 3차 보완(Fable A-09~A-14) staff 갈래 로컬 DB 시험."""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta

import psycopg
import pytest

from app.core import auth
from tests.conftest import needs_db, session_dsn
from tests.test_flow import As, _login, client, post_report  # noqa: F401

pytestmark = needs_db

SS_ZONE, KD_ZONE = "SS-2", "KD-1"
SS_AREA = "seongsu-cafe"
OK_TEXT = "확인하고 있어요 조금만 기다려 주세요"
FINAL_TEXT = "조치를 마쳤어요 이용해 주셔서 감사해요"


@pytest.fixture(scope="module")
def ops_login(client):  # noqa: F811
    return _login(client, "ops")


@pytest.fixture(scope="module")
def duty_login(client):  # noqa: F811
    return _login(client, "duty")


@pytest.fixture(scope="module")
def gu_login(client):  # noqa: F811
    return _login(client, "gu")


def _patch_profile(monkeypatch, area_ids: list[str], roles=("duty", "gu")) -> None:
    real = auth.load_profile

    async def patched(user_id: str):
        prof = await real(user_id)
        if prof is not None and prof["role"] in roles:
            prof = {**prof, "area_ids": list(area_ids)}
        return prof

    monkeypatch.setattr(auth, "load_profile", patched)


@pytest.fixture()
def seongsu_only(monkeypatch):
    _patch_profile(monkeypatch, [SS_AREA])


@pytest.fixture()
def no_area(monkeypatch):
    _patch_profile(monkeypatch, [])


def _q(sql: str, *args, fetch: bool = True) -> list:
    with psycopg.connect(session_dsn(), autocommit=True) as conn:
        cur = conn.execute(sql, args)
        return cur.fetchall() if fetch else []


def _make(client, created_reports, zone: str = SS_ZONE) -> str:  # noqa: F811
    client.cookies.clear()
    _q("delete from app.rate_limits where key like 'newdev%%'", fetch=False)
    r = post_report(client, zone, f"가게 앞 음악 소리가 커요 {uuid.uuid4().hex[:6]}")
    assert r.status_code == 201, r.text
    code = r.json()["public_code"]
    created_reports.append(code)
    return str(_q("select id from app.reports where public_code = %s", code)[0][0])


# ---- A-09 ---------------------------------------------------------------------
def test_since_catches_late_commit(client, duty_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    with psycopg.connect(session_dsn()) as w:  # 조회보다 먼저 시작해 나중에 커밋되는 쓰기
        w.execute("update app.reports set needs_review = not needs_review where id = %s", (rid,))
        first = duty_login.get("/api/v1/reports?limit=200")
        assert first.status_code == 200
        server_time = first.json()["server_time"]
        w.commit()
    again = duty_login.get(f"/api/v1/reports?limit=200&since={server_time}")
    assert rid in {i["id"] for i in again.json()["items"]}


def test_since_removed_ids_also_overlap(client, ops_login, duty_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    with psycopg.connect(session_dsn()) as w:
        w.execute("update app.reports set archived_at = now() where id = %s", (rid,))
        first = duty_login.get("/api/v1/reports?limit=1")
        server_time = first.json()["server_time"]
        w.commit()
    again = duty_login.get(f"/api/v1/reports?limit=1&since={server_time}")
    assert rid in again.json()["removed_ids"]


def test_since_old_change_not_returned(client, duty_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    future = (datetime.now().astimezone() + timedelta(minutes=5)).isoformat()
    again = duty_login.get("/api/v1/reports?limit=200&since=" + future.replace("+", "%2B"))
    assert rid not in {i["id"] for i in again.json()["items"]}


# ---- A-10 / A-11 --------------------------------------------------------------
def _resolve(*ids: str) -> None:
    for st in ("assigned", "acked", "resolved"):  # 상태 전이 트리거가 한 칸씩만 허용한다
        _q("update app.reports set status = %s::app.report_status where id = any(%s::uuid[])", st, list(ids), fetch=False)


def _resolved_group(client, created_reports, n: int = 2) -> list[str]:  # noqa: F811
    ids = [_make(client, created_reports) for _ in range(n)]
    root = ids[0]
    _resolve(*ids)
    _q("update app.reports set group_id = %s where id = any(%s::uuid[])", root, ids[1:], fetch=False)
    return ids


def test_group_reply_concurrent_no_deadlock(client, duty_login, created_reports):  # noqa: F811
    codes: list[int] = []
    for _ in range(4):
        a, b = _resolved_group(client, created_reports)
        barrier = threading.Barrier(2)

        def go(rid: str, barrier: threading.Barrier = barrier) -> None:
            barrier.wait()
            body = {"text": FINAL_TEXT, "text_ko": FINAL_TEXT, "kind": "final"}
            codes.append(duty_login.post(f"/api/v1/reports/{rid}/reply", json=body).status_code)

        ts = [threading.Thread(target=go, args=(x,)) for x in (a, b)]
        [t.start() for t in ts]
        [t.join() for t in ts]
    assert 503 not in codes, codes
    assert 200 in codes


def test_progress_after_final_is_conflict(client, duty_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    _resolve(rid)
    fin = duty_login.post(f"/api/v1/reports/{rid}/reply", json={"text": FINAL_TEXT, "text_ko": FINAL_TEXT, "kind": "final"})
    assert fin.status_code == 200, fin.text
    late = duty_login.post(f"/api/v1/reports/{rid}/reply", json={"text": OK_TEXT, "text_ko": OK_TEXT, "kind": "progress"})
    assert late.status_code == 409, late.text
    assert _q("select count(*) from app.replies where report_id = %s and approved_kind = 'progress'", rid)[0][0] == 0


def test_progress_before_final_still_ok(client, duty_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    r = duty_login.post(f"/api/v1/reports/{rid}/reply", json={"text": OK_TEXT, "text_ko": OK_TEXT, "kind": "progress"})
    assert r.status_code == 200, r.text


# ---- A-13 ---------------------------------------------------------------------
def test_areas_empty_area_ids_returns_nothing(duty_login, gu_login, ops_login, no_area):
    assert duty_login.get("/api/v1/areas").json()["areas"] == []
    assert gu_login.get("/api/v1/areas").json()["areas"] == []
    assert len(ops_login.get("/api/v1/areas").json()["areas"]) >= 5  # 운영은 전체


def test_areas_scoped_to_own_area(duty_login, seongsu_only):
    assert [a["id"] for a in duty_login.get("/api/v1/areas").json()["areas"]] == [SS_AREA]


def test_brief_empty_area_ids(gu_login, ops_login, no_area, client, created_reports):  # noqa: F811
    _make(client, created_reports)
    r = gu_login.get("/api/v1/ops/brief")
    assert r.status_code == 200, r.text
    text = r.json()["text"]
    assert "민원 0건" in text and "근무표 없음" in text, text
    assert "민원 0건" not in ops_login.get("/api/v1/ops/brief").json()["text"]


# ---- A-14 ---------------------------------------------------------------------
def _nid(rid: str) -> int:
    return int(_q("select id from app.notifications where report_id = %s and kind = 'new_report' and target_role = 'duty'", rid)[0][0])


def test_read_other_area_notification_404(client, duty_login, seongsu_only, created_reports):  # noqa: F811
    ss = _make(client, created_reports, SS_ZONE)
    kd = _make(client, created_reports, KD_ZONE)
    n_ss, n_kd = _nid(ss), _nid(kd)
    assert duty_login.post(f"/api/v1/notifications/{n_kd}/read").status_code == 404
    assert _q("select read_at from app.notifications where id = %s", n_kd)[0][0] is None
    assert duty_login.post(f"/api/v1/notifications/{n_ss}/read").status_code == 204
    assert _q("select read_at from app.notifications where id = %s", n_ss)[0][0] is not None


def test_read_notification_empty_area_404(client, duty_login, no_area, created_reports):  # noqa: F811
    ss = _make(client, created_reports, SS_ZONE)
    assert duty_login.post(f"/api/v1/notifications/{_nid(ss)}/read").status_code == 404
