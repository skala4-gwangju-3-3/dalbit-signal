"""브랜치 이음새: staff 의 redact_text(전화 마스크 → 주소 가림)와 ai-cost 의 NFKC 전화 마스크가 함께 돌 때. DB 없음."""
from __future__ import annotations

import pytest

from app.domain.ai.intake import mask_pii_regex
from app.domain.reports.redact import redact_text

SAMPLES = [
    "연락은 ０１０-１２３４-５６７８ 로 주세요. 테헤란로 152 앞입니다",  # 전각 전화 + 도로명
    "０１０.１２３４.５６７８ 에게 101동 1203호로 전화",  # 전각 점 구분 전화 + 동호수
    "010 (1234) 5678, 와우산로29길 14-2, 12번지",  # 괄호 낀 전화 + 주소 둘
    "٠١٠-١٢٣٤-٥٦٧٨ 으로 연락, 역삼동 12번지",  # 아랍-인도 숫자 전화 + 번지
]


@pytest.mark.parametrize("text", SAMPLES)
def test_redact_text_hides_phone_and_address_together(text):
    out = redact_text(text)
    for leftover in ("1234", "5678", "0101", "152", "1203", "14-2", "12번지"):
        assert leftover not in out, (leftover, out)


@pytest.mark.parametrize("text", SAMPLES)
def test_redact_text_is_idempotent_no_double_mask(text):
    """한 번 가린 글을 다시 가려도 같다(자리표시가 다음 단계 정규식에 걸려 [[전화]] 처럼 겹치지 않는다)."""
    once = redact_text(text)
    assert redact_text(once) == once
    assert "[[" not in once and "]]" not in once
    # 전화 마스크만 먼저 돌린 결과를 한 번 더 넣어도 같은 자리표시 하나로 남는다
    pre, _ = mask_pii_regex(text)
    assert mask_pii_regex(pre)[0] == pre
