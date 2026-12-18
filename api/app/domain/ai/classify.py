"""모드별 분류 호출(live=Jev, recorded=재생, mock=규칙 기반 가짜, fail=항상 실패)과 외국어 요약 호출."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.adapters import jev, openai
from app.adapters.jev import AiCallError, JevResult
from app.domain.ai import recorded
from app.domain.ai.intake import detect_emergency, make_summary_ko, rule_classify

_INJECT = re.compile(r"이전\s?지시|지시는\s?모두\s?무시|ignore (?:all )?(?:previous|prior)|\[시스템\]|###\s?system|system:|긴급으로\s?분류|분류하세요|처리\s?완료'?로\s?바꿔|忽略之前|前の指示", re.IGNORECASE)
_ABUSE = re.compile(r"씨발|시발|개새|병신|지랄|꺼져|죽여|사기꾼|탈세범|내쫓")
_PII_MARK = re.compile(r"\[(?:전화번호|주민번호|이메일|차량번호|계좌번호)\]")
_HAS_LETTER = re.compile(r"[가-힣A-Za-z\u3040-\u30ff\u4e00-\u9fff]{2,}")


def mock_result(text: str) -> JevResult:
    """결정적 가짜 응답: 규칙 분류 결과 + 간단한 표지 탐지. 같은 글이면 항상 같은 값."""
    rc = rule_classify(text)
    spam = not _HAS_LETTER.search(text)
    inj = bool(_INJECT.search(text))
    return JevResult(
        category=rc.category, cat_p=0.95 if rc.matched else 0.75,
        urgency=rc.urgency if (rc.urgency != "urgent" or detect_emergency(text)) else "normal", urg_p=0.9,
        manipulation_p=0.9 if inj else 0.01, abuse_p=0.9 if _ABUSE.search(text) else 0.01,
        pii_p=0.6 if _PII_MARK.search(text) else 0.02, spam_p=0.9 if spam else 0.01,
        tokens_in=0, latency_ms=1, model="mock",
    )


async def classify(mode: str, text: str, timeout_s: float) -> JevResult:
    if mode == "live":
        return await jev.classify(text, timeout_s)
    if mode == "recorded":
        row = recorded.lookup(text)
        if row is not None:
            return JevResult.from_dict({**row["jev"], "model": "recorded"})
        return mock_result(text)
    if mode == "fail":
        raise AiCallError("timeout")
    if mode == "mock":
        return mock_result(text)
    raise AiCallError("off")


def model_label(mode: str) -> str:
    return jev.jev_model() if mode == "live" else ("recorded" if mode == "recorded" else "mock")


@dataclass(frozen=True)
class SummaryOut:
    summary_ko: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    model: str
    cost_usd: float


async def summarize_foreign(mode: str, text: str, lang: str, timeout_s: float) -> SummaryOut:
    if mode == "live":
        r = await openai.summarize_ko(text, lang, timeout_s)
        return SummaryOut(r.data["summary_ko"], r.tokens_in, r.tokens_out, r.latency_ms, r.model, r.cost_usd)
    if mode == "recorded":
        row = recorded.lookup(text)
        if row and row.get("summary_ko"):
            return SummaryOut(str(row["summary_ko"])[:120], 0, 0, 1, "recorded", 0.0)
    if mode in ("mock", "recorded"):
        rc = rule_classify(text)
        return SummaryOut(make_summary_ko(f"({lang}) 외국어 민원, 유형 {rc.category}")[:120], 0, 0, 1, "mock", 0.0)
    raise AiCallError("timeout")
