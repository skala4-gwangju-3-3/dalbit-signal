"""가게 역할 요약(summary_ko) 개인정보 가림: 패턴별 + 오탐 없음 + 역할별."""
from __future__ import annotations

import pytest

from app.core.auth import Principal
from app.domain.reports import view
from app.domain.reports.redact import HIDDEN_SUMMARY, mask_address, redact_text, summary_for


@pytest.mark.parametrize(
    ("src", "gone"),
    [
        ('"010-1234-5678로 연락 달라"는 민원', "1234-5678"),
        ('"01012345678 사장님"라는 민원', "01012345678"),
        ('"02-123-4567에 전화"라는 민원', "123-4567"),
        ('"031 123 4567 번호"라는 민원', "123 4567"),
        ('"kim.dong@example.com 으로 보내"라는 민원', "example.com"),
        ('"12가3456 차량이 막고 있음"라는 민원', "12가3456"),
        ('"서울 123가 4567 차"라는 민원', "4567"),
        ('"서울시 마포구 와우산로 29길 14-2 앞"라는 민원', "14-2"),
        ('"테헤란로 152 앞 소음"라는 민원', "152"),
        ('"망원동 123-4번지 골목"라는 민원', "123-4"),
        ('"101동 1203호 이웃"라는 민원', "1203"),
        ('"502호에서 소리"라는 민원', "502"),
    ],
)
def test_pattern_is_masked(src: str, gone: str) -> None:
    out = redact_text(src)
    assert gone not in out, out


@pytest.mark.parametrize(
    "src",
    [
        '"밤 22:30 이후 소음"라는 민원',
        '"23시 30분부터 새벽 2:15까지"라는 민원',
        '"1만 5000원 바가지 요금"라는 민원',
        '"결제 12,000원 환불 요청"라는 민원',
        '"홍대 상권 골목 쓰레기"라는 민원',
        '"성수 연무장길 일대 소음"라는 민원',
        '"강남대로 3번 출구 앞 흡연"라는 민원',
        '"2호선 막차 시간 이후 소음"라는 민원',
        '"가로 3미터 적치물 통로"라는 민원',
        '"5명이 새벽 3시까지 고성"라는 민원',
        '"2호점 앞 3층 테라스"라는 민원',
        '"2026.12.18 밤 11:40"라는 민원',
    ],
)
def test_no_false_positive(src: str) -> None:
    assert redact_text(src) == src


def test_address_keeps_road_name() -> None:
    assert mask_address("테헤란로 152 앞") == "테헤란로 [상세주소] 앞"


def _p(role: str) -> Principal:
    return Principal("u1", role, "n", "s1" if role == "merchant" else None, [], "cookie")


def test_merchant_masked_others_raw() -> None:
    s = '"010-1234-5678 사장 전화"라는 민원'
    assert "1234" not in (summary_for("merchant", s, {}, 0.5) or "")
    for role in ("duty", "ops", "gu"):
        assert summary_for(role, s, {}, 0.5) == s
    assert summary_for("merchant", None, {}, 0.5) is None


def test_merchant_pii_flag_hides_summary_entirely() -> None:
    row = {"ai_flags": {"pii": 0.9}}
    assert summary_for("merchant", "홍길동이 소음", row, 0.5) == HIDDEN_SUMMARY
    assert summary_for("merchant", "홍길동이 소음", {"ai_flags": {"pii": 0.2}}, 0.5) == "홍길동이 소음"
    assert summary_for("duty", "홍길동이 소음", row, 0.5) == "홍길동이 소음"


def test_core_applies_role_mask() -> None:
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    r = {
        "id": "i", "public_code": "c", "zone_id": "z", "zone_name": "Z", "area_id": "a", "status": "received", "category": "noise", "urgency": "normal",
        "summary_ko": '"010-9999-8888 연락"라는 민원', "ai_flags": {}, "ai_source": "rule", "ai_confidence": None, "needs_review": False, "review_reasons": [],
        "is_flagged": False, "emergency_notice": False, "created_at": now, "updated_at": now, "ack_due_at": now + timedelta(1), "action_due_at": now + timedelta(1),
        "reply_due_at": now + timedelta(1), "acked_at": None, "resolved_at": None, "replied_at": None, "ack_remaining_s": 10, "action_remaining_s": 10,
        "reply_remaining_s": 10, "store_count": 1, "group_id": None, "group_size": 1, "is_demo_case": False, "demo_shift_min": None, "is_synthetic": False, "lang": "ko",
    }
    assert "9999" not in view.core(r, _p("merchant"))["summary_ko"]
    assert "9999" in view.core(r, _p("duty"))["summary_ko"]
