"""역할별 응답 가림. 가게(merchant)에는 신고 요약(summary_ko)에서 개인정보를 서버가 가려 내보낸다.

AI·템플릿 요약은 신고 원문의 첫 문장을 따오므로, 본문(text_masked)을 숨기는 것만으로는 새어 나간다.
전화·이메일·차량번호·계좌는 기존 mask_pii_regex를 쓰고, 상세 주소(번지·동호수·도로명 건물번호)만 여기서 더한다.
당번·운영·구청은 본문 원문을 이미 보므로(view.can_see_text) 요약도 그대로 둔다.
"""
from __future__ import annotations

import re
from typing import Any

from app.domain.ai.intake import mask_pii_regex

HIDDEN_SUMMARY = "개인정보가 포함된 민원이에요(요약 숨김)"
_ADDR = "[상세주소]"

# 12번지, 12-3번지
_BUNJI = re.compile(r"(?<!\d)\d{1,5}(?:-\d{1,4})?\s?번지")
# 101동 1203호 / 1203호 (3호선·2호점·1호기 제외)
_DONG_HO = re.compile(r"(?<!\d)\d{1,4}\s?동\s?\d{1,4}\s?호(?![선점기])")
_HO = re.compile(r"(?<![\d\-])\d{2,4}\s?호(?![선점기\d])")
# 도로명 건물번호: 테헤란로 152, 와우산로29길 14-2. 가로 3미터·3번 출구·5분 같은 단위가 붙으면 제외
_ROAD = re.compile(
    r"([가-힣]{1,12}(?:대로|로|길)(?:\s?\d{1,3}\s?(?:번)?길)?)\s?\d{1,4}(?:-\d{1,3})?"
    r"(?![\d\-]|\s?(?:m|km|㎞|미터|분|명|개|번(?!길)|시|원|%|배|차선|층|호선|곳|대|초|살|세|월|일|년|위|등|회|길))"
)


def mask_address(text: str) -> str:
    t = _DONG_HO.sub(_ADDR, text)
    t = _BUNJI.sub(_ADDR, t)
    t = _HO.sub(_ADDR, t)
    return _ROAD.sub(lambda m: f"{m.group(1)} {_ADDR}", t)


def redact_text(text: str) -> str:
    masked, _ = mask_pii_regex(text)
    return mask_address(masked)


def pii_flagged(ai_row: dict[str, Any] | None, pii_min: float) -> bool:
    pii = ((ai_row or {}).get("ai_flags") or {}).get("pii")
    return pii is not None and float(pii) >= pii_min


def pii_cleared(ai_row: dict[str, Any] | None, pii_min: float) -> bool:
    """AI가 '개인정보 낮음'(임계 미만)이라고 판정했거나 합성 데이터일 때만 True. 판정이 없으면 False(안전 기본값)."""
    if (ai_row or {}).get("is_synthetic"):
        return not pii_flagged(ai_row, pii_min)
    pii = ((ai_row or {}).get("ai_flags") or {}).get("pii")
    return pii is not None and float(pii) < pii_min


def summary_for(role: str, summary: str | None, ai_row: dict[str, Any] | None, pii_min: float, *, read_only: bool = False) -> str | None:
    """가게·둘러보기(read_only)에는 개인정보 낮음 판정이 없거나 의심·표시(is_flagged) 건이면 요약을 통째로 숨기고, 낮음 판정이면 패턴을 가려서 준다.

    직원 로그인(당번·운영·구청)은 원문을 보므로 그대로 둔다."""
    if summary is None or (role != "merchant" and not read_only):
        return summary
    if (ai_row or {}).get("is_flagged") or not pii_cleared(ai_row, pii_min):
        return HIDDEN_SUMMARY
    return redact_text(summary)
