"""12/20 2차 보완 직원 쓰기 경로(M3·L18·L20·L21·L23) 로컬 DB 시험."""
from __future__ import annotations

import uuid

import psycopg
import pytest

from app.core import appsettings
from tests.conftest import needs_db, session_dsn
from tests.test_flow import As, _login, client, post_report  # noqa: F401

pytestmark = needs_db

SS_AREA = "seongsu-cafe"


@pytest.fixture(scope="module")
def ops_login(client):  # noqa: F811
    return _login(client, "ops")


@pytest.fixture(scope="module")
def duty_login(client):  # noqa: F811
    return _login(client, "duty")


@pytest.fixture(scope="module")
def merchant_login(client):  # noqa: F811
    return _login(client, "merchant1")


def _q(sql: str, *args, fetch: bool = True) -> list:
    with psycopg.connect(session_dsn(), autocommit=True) as conn:
        cur = conn.execute(sql, args)
        return cur.fetchall() if fetch else []


def _make(client, created_reports, zone: str = "SS-2", text: str | None = None) -> str:  # noqa: F811
    client.cookies.clear()
    _q("delete from app.rate_limits where key like 'newdev%%'", fetch=False)
    r = post_report(client, zone, text or f"가게 앞 음악 소리가 커요 {uuid.uuid4().hex[:6]}")
    assert r.status_code == 201, r.text
    code = r.json()["public_code"]
    created_reports.append(code)
    return str(_q("select id from app.reports where public_code = %s", code)[0][0])


def _stores(area: str, same: bool, n: int = 2) -> list[str]:
    op = "=" if same else "<>"
    rows = _q(f"select s.id from app.stores s join app.zones z on z.id = s.zone_id where s.active and z.area_id {op} %s order by s.id limit %s", area, n)
    return [str(r[0]) for r in rows]


# ---- M3 -----------------------------------------------------------------------
def _seed_named(rid: str) -> None:
    _q(
        "update app.reports set text_masked = %s, summary_ko = %s, ai_flags = '{\"pii\": 0.1}'::jsonb where id = %s",
        "김민수 씨가 가게 앞에서 소리를 질러요", '"김민수 씨가 가게 앞에서 소리를 질러요"라는 민원', rid, fetch=False,
    )
    _q("insert into app.replies (report_id, lang, draft_text, draft_text_ko, draft_source, draft_created_at) values (%s,'ko','김민수 님 건은 확인했어요','김민수 님 건은 확인했어요','template', now())", rid, fetch=False)


def test_mask_rewrites_summary_ko(client, ops_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    _seed_named(rid)
    r = ops_login.post(f"/api/v1/reports/{rid}/mask", json={"spans": [{"start": 0, "end": 3}]})
    assert r.status_code == 200, r.text
    assert "김민수" not in r.json()["summary_ko"] and "○○○" in r.json()["summary_ko"]
    assert "김민수" not in _q("select summary_ko from app.reports where id = %s", rid)[0][0]
    ev = [e for e in r.json()["events"] if e["type"] == "masked"][-1]
    assert ev["detail"].get("summary_rebuilt") is True


def test_mask_clears_unapproved_draft(client, ops_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    _seed_named(rid)
    r = ops_login.post(f"/api/v1/reports/{rid}/mask", json={"spans": [{"start": 0, "end": 3}]})
    assert r.status_code == 200, r.text
    assert r.json()["replies"]["draft"] is None
    assert _q("select draft_text, draft_text_ko from app.replies where report_id = %s", rid) == [(None, None)]


def test_mask_keeps_approved_reply(client, ops_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    _seed_named(rid)
    _q(
        "insert into app.replies (report_id, lang, approved_text, approved_text_ko, approved_kind, approved_at) values (%s,'ko','확인했어요 감사합니다','확인했어요 감사합니다','progress', now())",
        rid, fetch=False,
    )
    assert ops_login.post(f"/api/v1/reports/{rid}/mask", json={"spans": [{"start": 0, "end": 3}]}).status_code == 200
    assert _q("select approved_text from app.replies where report_id = %s and approved_at is not null", rid) == [("확인했어요 감사합니다",)]


def test_merchant_view_has_no_unmasked_summary_after_mask(client, ops_login, merchant_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    _seed_named(rid)
    sid = merchant_login.get("/api/v1/me").json()["store_id"]
    _q("update app.reports set store_ids = array[%s]::uuid[] where id = %s", sid, rid, fetch=False)  # 이 가게에 배정된 건으로
    before = merchant_login.get(f"/api/v1/reports/{rid}").json()
    assert "김민수" in before["summary_ko"]  # 마스킹 전엔 낮음 판정이라 그대로 나간다
    assert ops_login.post(f"/api/v1/reports/{rid}/mask", json={"spans": [{"start": 0, "end": 3}]}).status_code == 200
    after = merchant_login.get(f"/api/v1/reports/{rid}").json()
    assert "김민수" not in after["summary_ko"] and "김민수" not in (after["text_masked"] or "")
    items = {i["id"]: i for i in merchant_login.get("/api/v1/reports?limit=200").json()["items"]}
    assert "김민수" not in items[rid]["summary_ko"]


# ---- L18 ----------------------------------------------------------------------
def test_detail_hidden_report_404_for_non_ops(client, ops_login, duty_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    assert duty_login.get(f"/api/v1/reports/{rid}").status_code == 200
    assert ops_login.post(f"/api/v1/reports/{rid}/hide", json={"reason": "test"}).status_code == 200  # 처리 응답은 그대로 200
    assert duty_login.get(f"/api/v1/reports/{rid}").status_code == 404
    assert ops_login.get(f"/api/v1/reports/{rid}").status_code == 200
    rid2 = _make(client, created_reports)
    _q("update app.reports set is_test = true where id = %s", rid2, fetch=False)
    assert duty_login.get(f"/api/v1/reports/{rid2}").status_code == 404
    assert ops_login.get(f"/api/v1/reports/{rid2}").status_code == 200
    rid3 = _make(client, created_reports)
    _q("update app.reports set archived_at = now() where id = %s", rid3, fetch=False)
    assert duty_login.get(f"/api/v1/reports/{rid3}").status_code == 404


# ---- L20 ----------------------------------------------------------------------
def test_reply_text_ko_is_validated(client, duty_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    bad = duty_login.post(f"/api/v1/reports/{rid}/reply", json={"text": "확인하고 있어요 조금만 기다려 주세요", "text_ko": "연락은 010-1234-5678 로 주세요", "kind": "progress"})
    assert bad.status_code == 422 and bad.json()["code"] == "REPLY_REJECTED", bad.text
    assert _q("select count(*) from app.replies where report_id = %s and approved_at is not null", rid)[0][0] == 0
    ok = duty_login.post(f"/api/v1/reports/{rid}/reply", json={"text": "확인하고 있어요 조금만 기다려 주세요", "text_ko": "확인하고 있어요 조금만 기다려 주세요", "kind": "progress"})
    assert ok.status_code == 200, ok.text


# ---- L21 ----------------------------------------------------------------------
def test_zone_alerts_merchant_scope(client, monkeypatch, ops_login, merchant_login, created_reports):  # noqa: F811
    _make(client, created_reports, "SS-2")
    _make(client, created_reports, "KD-1")
    real = appsettings.get

    async def get(key, default=None):
        return {"window_min": 60, "threshold": 1} if key == "zone_alert" else await real(key, default)

    monkeypatch.setattr(appsettings, "get", get)
    ops_z = {a["zone_id"] for a in ops_login.get("/api/v1/reports?limit=1").json()["zone_alerts"]}
    assert {"SS-2", "KD-1"} <= ops_z
    m_z = {a["zone_id"] for a in merchant_login.get("/api/v1/reports?limit=1").json()["zone_alerts"]}
    assert m_z <= {"SS-2"} and "KD-1" not in m_z


# ---- L23 ----------------------------------------------------------------------
def test_reassign_rejects_other_area_store(client, ops_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    other, same = _stores(SS_AREA, False, 1), _stores(SS_AREA, True, 1)
    assert other and same
    bad = ops_login.post(f"/api/v1/reports/{rid}/reassign", json={"store_ids": other, "reason": "시험"})
    assert bad.status_code == 422, bad.text
    assert str(other[0]) not in {str(x) for x in _q("select unnest(store_ids) from app.reports where id = %s", rid) for x in x}
    assert ops_login.post(f"/api/v1/reports/{rid}/reassign", json={"store_ids": same, "reason": "시험"}).status_code == 200


def test_category_change_leaves_group(client, ops_login, created_reports):  # noqa: F811
    a, b, c = (_make(client, created_reports) for _ in range(3))
    _q("update app.reports set category = 'noise', group_id = null where id = %s", a, fetch=False)
    _q("update app.reports set category = 'noise', group_id = %s where id = any(%s::uuid[])", a, [b, c], fetch=False)
    r = ops_login.post(f"/api/v1/reports/{b}/reassign", json={"category": "trash", "reason": "시험"})
    assert r.status_code == 200, r.text
    assert _q("select group_id from app.reports where id = %s", b)[0][0] is None
    assert str(_q("select group_id from app.reports where id = %s", c)[0][0]) == a  # 다른 구성원은 그대로
    # 대표가 유형을 바꾸면 구성원도 풀린다(pipeline._group 과 같은 규칙)
    assert ops_login.post(f"/api/v1/reports/{a}/reassign", json={"category": "trash", "reason": "시험"}).status_code == 200
    assert _q("select group_id from app.reports where id = %s", c)[0][0] is None


def test_reply_fanout_skips_closed(client, ops_login, created_reports):  # noqa: F811
    a, b = _make(client, created_reports), _make(client, created_reports)
    for x in (a, b):  # 상태 전이는 트리거가 지켜 주므로 API 로 한 단계씩 밟는다
        assert ops_login.post(f"/api/v1/reports/{x}/ack").status_code == 200
        assert ops_login.post(f"/api/v1/reports/{x}/resolve", json={"code": "cleaned"}).status_code == 200
    assert ops_login.post(f"/api/v1/reports/{b}/reply", json={"text": "먼저 처리했어요 감사합니다", "kind": "final"}).status_code == 200
    _q("update app.reports set group_id = %s where id = %s", a, b, fetch=False)
    _q("delete from app.replies where report_id = %s", b, fetch=False)
    r = ops_login.post(f"/api/v1/reports/{a}/reply", json={"text": "조치를 마쳤어요 감사합니다", "kind": "final"})
    assert r.status_code == 200, r.text
    assert _q("select count(*) from app.replies where report_id = %s", b)[0][0] == 0  # 이미 끝난 구성원에는 회신이 복사되지 않는다
    assert _q("select count(*) from app.replies where report_id = %s and approved_at is not null", a)[0][0] == 1


def test_removed_store_notification_voided(client, ops_login, created_reports):  # noqa: F811
    rid = _make(client, created_reports)
    s1, s2 = _stores(SS_AREA, True, 2)
    assert ops_login.post(f"/api/v1/reports/{rid}/reassign", json={"store_ids": [s1], "reason": "시험"}).status_code == 200
    assert _q("select count(*) from app.notifications where report_id = %s and target_store_id = %s and voided_at is null", rid, s1)[0][0] == 1
    assert ops_login.post(f"/api/v1/reports/{rid}/reassign", json={"store_ids": [s2], "reason": "시험"}).status_code == 200
    assert _q("select count(*) from app.notifications where report_id = %s and target_store_id = %s and voided_at is null", rid, s1)[0][0] == 0
    assert _q("select count(*) from app.notifications where report_id = %s and target_store_id = %s and voided_at is null", rid, s2)[0][0] == 1
