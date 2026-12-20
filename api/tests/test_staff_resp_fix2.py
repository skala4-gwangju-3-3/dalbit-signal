"""12/20 2차 보완(감사 트리아지 (a)) 직원·가게·둘러보기 응답 가림. DB 없이 도는 단위 시험.

M7 · L12 · L18 · L24 · L37 · P3 · L02. 같은 영역의 DB 시험은 test_staff_resp_fix2_db.py.
"""
from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import appsettings, auth
from app.core.areas import AREA_IDS, known, known_strict
from app.core.errors import ApiError
from app.domain.mail import service as mail
from app.domain.reports import view
from app.domain.reports.redact import HIDDEN_SUMMARY
from app.routers import duty, staff_reports

ADDR_TEXT = "테헤란로 152 앞 음악 소리가 커요"
STORE = uuid.uuid4()


def _guest(role: str = "ops") -> auth.Principal:
    return auth.guest_principal(str(uuid.uuid4()), role, str(STORE) if role == "merchant" else None)


def _merchant() -> auth.Principal:
    return auth.Principal(user_id=uuid.uuid4(), role="merchant", display_name="가게", store_id=STORE)


def _staff(role: str = "ops", area_ids: list[str] | None = None) -> auth.Principal:
    return auth.Principal(user_id=uuid.uuid4(), role=role, display_name="직원", area_ids=area_ids or [])


def _core_row(**kw: Any) -> dict[str, Any]:
    return defaultdict(lambda: None, {"is_demo_case": False, "group_size": 1, "summary_ko": f'"{ADDR_TEXT}"라는 민원', "ai_flags": {"pii": 0.1}, **kw})


@pytest.fixture(autouse=True)
def _no_deadline(monkeypatch):
    monkeypatch.setattr(view, "deadline", lambda *a: None)


# ---- M7 -----------------------------------------------------------------------
def test_guest_summary_redacts_address():
    out = view.core(_core_row(), _guest())["summary_ko"]
    assert "152" not in out and "[상세주소]" in out


def test_merchant_summary_still_redacts_address():
    assert "152" not in view.core(_core_row(), _merchant())["summary_ko"]


def test_staff_summary_unredacted():
    assert "152" in view.core(_core_row(), _staff())["summary_ko"]


class _Conn:
    def __init__(self, row: dict[str, Any]):
        self.row = row

    async def execute(self, *a: Any):
        return self

    async def fetchone(self):
        return self.row


def _row(**kw: Any) -> dict[str, Any]:
    base = {
        "area_id": "seongsu-cafe", "store_ids": [STORE], "stores_j": [], "events_j": [], "text_masked": ADDR_TEXT, "ai_flags": {"pii": 0.1},
        "replies_j": [], "resolve_code": None, "resolve_memo": "502호 방문", "feedback_score": None,
        "is_flagged": False, "archived_at": None, "is_sandbox": False, "is_test": False, "raw_status": "assigned",
    }
    return {**base, **kw}


@pytest.fixture()
def detail_env(monkeypatch):
    async def get(key, default=None):
        return default

    async def off():
        return False

    monkeypatch.setattr(appsettings, "get", get)
    monkeypatch.setattr(mail, "enabled", off)
    monkeypatch.setattr(view, "detail", lambda r, p, **kw: kw)


def _detail(row: dict[str, Any], p: auth.Principal, **kw: Any) -> dict[str, Any]:
    return asyncio.run(staff_reports.load_detail(_Conn(row), uuid.uuid4(), p, **kw))


def test_merchant_text_masked_redacts_address(detail_env):
    assert "152" not in _detail(_row(), _merchant())["text_masked"]
    assert "152" not in _detail(_row(), _guest())["text_masked"]


def test_staff_text_unredacted(detail_env):
    assert _detail(_row(), _staff())["text_masked"] == ADDR_TEXT


# ---- L12 ----------------------------------------------------------------------
def test_merchant_cannot_read_flagged_text(detail_env):
    row = _row(is_flagged=True)
    for p in (_merchant(), _guest(), _guest("merchant")):
        assert view.can_see_text(p, row, 0.5) is False
        assert _detail(row, p)["text_masked"] is None
    assert view.can_see_text(_staff(), row, 0.5) is True  # 직원은 그대로
    crow = _core_row(is_flagged=True)
    assert view.core(crow, _merchant())["summary_ko"] == HIDDEN_SUMMARY
    assert view.core(crow, _guest())["summary_ko"] == HIDDEN_SUMMARY
    assert view.core(crow, _staff())["summary_ko"] != HIDDEN_SUMMARY


# ---- L18 ----------------------------------------------------------------------
@pytest.mark.parametrize("field,val", [("archived_at", "2026-12-01"), ("is_sandbox", True), ("is_test", True), ("raw_status", "hidden")])
def test_detail_hidden_report_404_for_non_ops(detail_env, field, val):
    row = _row(**{field: val})
    for p in (_merchant(), _staff("duty", ["seongsu-cafe"]), _staff("gu", ["seongsu-cafe"]), _guest()):
        with pytest.raises(ApiError) as e:
            _detail(row, p, strict=True)
        assert e.value.status == 404
    assert _detail(row, _staff("ops"), strict=True)["text_masked"] == ADDR_TEXT  # ops 는 본다
    assert _detail(row, _staff("duty", ["seongsu-cafe"]))  # 처리 응답(strict 아님)은 막지 않는다(숨기기 직후 응답 등)


def test_detail_normal_report_ok_in_strict(detail_env):
    assert _detail(_row(), _merchant(), strict=True)["text_masked"] is not None


# ---- L37 · P3 -----------------------------------------------------------------
def _events() -> list[dict[str, Any]]:
    return [{"id": 1, "created_at": None, "type": "escalated", "actor_role": "duty", "actor_id": None, "actor_name": "x",
             "detail": {"reason": "502호 민원인 김민수", "manual": True, "from": {"category": "noise"}}}]


def test_guest_events_detail_stripped_when_pii(detail_env):
    row = _row(ai_flags={"pii": 0.9}, events_j=_events())
    for p in (_guest(), _merchant()):
        d = _detail(row, p)["events"][0]["detail"]
        assert "reason" not in d and d["manual"] is True and d["from"] == {"category": "noise"}
    assert _detail(row, _staff())["events"][0]["detail"]["reason"] == "502호 민원인 김민수"
    # 가려도 되는 건(낮음 판정)은 그대로
    assert _detail(_row(events_j=_events()), _guest())["events"][0]["detail"]["reason"] == "502호 민원인 김민수"


def test_merchant_resolve_memo_hidden_when_pii_unknown(detail_env):
    assert _detail(_row(ai_flags={}), _merchant())["resolve_memo"] is None  # 판정 없음
    assert _detail(_row(ai_flags={"pii": 0.9}), _merchant())["resolve_memo"] is None
    assert _detail(_row(), _merchant())["resolve_memo"] == "502호 방문"  # 낮음 판정이면 그대로
    assert _detail(_row(ai_flags={}), _staff())["resolve_memo"] == "502호 방문"


# ---- L24 ----------------------------------------------------------------------
def _req(ip: str):
    return SimpleNamespace(headers={}, client=SimpleNamespace(host=ip))


def test_guest_rate_key_is_ip(monkeypatch):
    keys: list[str] = []
    monkeypatch.setattr(staff_reports, "mem_hit", lambda k, *a: (keys.append(k), (True, 0))[1])
    g1, g2, s = _guest(), _guest(), _staff()
    staff_reports.rate_staff(g1, _req("1.1.1.1"))
    staff_reports.rate_staff(g2, _req("1.1.1.1"))  # 새 둘러보기 id 로 바꿔도 같은 키
    staff_reports.rate_staff(g2, _req("2.2.2.2"))
    staff_reports.rate_staff(s, _req("1.1.1.1"))
    assert keys[0] == keys[1] and keys[0] != keys[2]
    assert str(g1.user_id) not in keys[0] and keys[0].startswith("staff:ip:")
    assert keys[3] == f"staff:{s.user_id}"  # 직원 로그인은 계정 기준 그대로


# ---- L02 ----------------------------------------------------------------------
def test_known_strict_has_no_fallback():
    assert known_strict([]) == [] and known_strict(None) == [] and known_strict(["nope"]) == []
    assert known_strict([AREA_IDS[1], AREA_IDS[0], "nope"]) == [a for a in AREA_IDS if a in (AREA_IDS[0], AREA_IDS[1])]
    assert known([]) == list(AREA_IDS)  # 기존 known 은 그대로(다른 사용처)


def test_duty_now_empty_area_ids_returns_nothing(monkeypatch):
    seen: list[list[str]] = []

    async def items(conn, area_ids, me, now):
        seen.append(list(area_ids))
        return []

    class _Tx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(duty, "duty_now_items", items)
    monkeypatch.setattr(duty.db, "tx", lambda: _Tx())
    monkeypatch.setattr(duty, "_rate", lambda p: None)
    asyncio.run(duty.get_duty_now(None, _staff("duty", [])))
    asyncio.run(duty.get_duty_now(None, _staff("gu", [])))
    asyncio.run(duty.get_duty_now(None, _staff("ops", [])))  # ops 는 전체
    assert seen == [list(AREA_IDS)]  # 당번·자치구는 빈 목록이면 조회 자체를 안 한다
