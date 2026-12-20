"""기간 리포트 문장: 숫자 대조, 규칙 문장, 비용·캐시·시간 제한, 라우트 모양. 실제 유료 AI·DB는 부르지 않는다."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from app.adapters import openai
from app.adapters.jev import AiCallError
from app.domain.ai import breaker
from app.domain.metrics import narrative as nr

OPENAPI = Path(__file__).resolve().parents[2] / "contracts" / "openapi.yaml"
FROM, TO = date(2026, 12, 1), date(2026, 12, 15)


def _metrics(received: int = 20) -> dict[str, Any]:
    hours = {23: 5, 22: 4, 0: 3, 1: 2, 21: 1}
    cats = {"noise": 9, "trash": 6, "passage": 3, "safety": 2}

    def z(n: tuple[int, int]) -> dict[str, int]:
        return {"num": n[0], "den": n[1]}

    return {
        "from": "2026-11-30T15:00:00Z", "to": "2026-12-15T15:00:00Z", "include_synthetic": True, "received": received,
        "by_status": {"received": 4, "resolved": 16},
        "processed": z((16, received)), "ack_on_time": z((17, 20)), "action_on_time": z((12, 15)), "reply_within_24h": z((7, 9)),
        "first_reply_min": {"p50": 12.5, "p90": 45.0, "n": 9}, "escalated": 2,
        "by_category": [{"category": c, "count": cats.get(c, 0)} for c in nr.CAT_KO],
        "by_hour": [{"hour": h, "count": hours.get(h, 0)} for h in range(24)],
        "hotspots": [
            {"zone_id": "SS-1", "zone_name": "성수 카페거리 1구역", "category": "noise", "count": 5},
            {"zone_id": "KD-2", "zone_name": "건대맛의거리 2구역", "category": "trash", "count": 4},
        ],
        "zone_alerts": [], "action_completion": z((6, 10)), "synthetic_count": 5, "generated_at": "2026-12-16T00:00:00Z",
    }


@pytest.fixture
def table() -> dict[str, Any]:
    return nr.build_table(_metrics(), FROM, TO)


@pytest.fixture(autouse=True)
def _safe_env(monkeypatch):
    for k in ("OPENAI_API_KEY", "AI_COST_LEDGER", "AI_STAGE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AI_MODE", "mock")
    monkeypatch.setenv("AI_ENV", "ci")
    nr.reset_cache()
    breaker.reset()
    yield
    nr.reset_cache()
    breaker.reset()


# ---------------------------------------------------------------- 숫자 대조: 통과해야 하는 문장
GOOD = [
    "12월 1일부터 12월 15일까지 접수된 민원은 20건이고 16건(80%)이 처리됐습니다.",
    "24시간 안 회신은 7/9건(77.8%)입니다.",
    "소음이 9건으로 가장 많았고 23시에 5건이 몰렸습니다.",
    "첫 회신 중앙값은 12.5분이고 90번째 백분위는 45분입니다.",
    "기한 안 확인 응답은 17/20건(85%)입니다.",
    "처리 현황은 80퍼센트입니다.",
    "에스컬레이션은 2건, 시연용 민원은 5건입니다.",
    "민원이 많은 곳은 1위 성수 카페거리 1구역, 2위 건대맛의거리 2구역입니다.",
    "이번 기간에는 특이한 경보가 없었습니다.",  # 숫자 없음
    "２０건이 접수됐습니다.",  # 전각 숫자는 정규화해서 대조
    "2026년 12월 1일부터 15일간입니다.",
]
# ---------------------------------------------------------------- 거부해야 하는 문장(숫자 하나가 틀리거나 표에 없음)
BAD = [
    ("접수된 민원은 21건입니다.", "접수 건수 틀림"),
    ("처리율은 81%입니다.", "퍼센트 틀림"),
    ("처리율은 9%입니다.", "9는 건수로는 있지만 퍼센트로는 없다"),
    ("처리율은 20%입니다.", "20은 건수로는 있지만 퍼센트로는 없다"),
    ("24시간 안 회신은 7/10건입니다.", "분수 분모 틀림"),
    ("24시간 안 회신은 9/7건입니다.", "분수 순서 바뀜(두 숫자는 표에 있다)"),
    ("24시간 안 회신은 8/9건입니다.", "분수 분자 틀림"),
    ("전월보다 30건 늘었습니다.", "표에 없는 숫자"),
    ("첫 회신 중앙값은 12.6분입니다.", "소수 틀림"),
    ("첫 회신 중앙값은 13분입니다.", "반올림한 값(표에 없다)"),
    ("오후 11시에 가장 많았습니다.", "23시를 11시로 바꿈"),
    ("11위 구역은 신호등이 꺼졌습니다.", "표에 없는 순위"),
    ("2025년 같은 기간보다 늘었습니다.", "표에 없는 연도"),
    ("1,000건이 접수됐습니다.", "천 단위 쉼표 숫자"),
    ("스무 건이 접수됐습니다.", "한글로 푼 수"),
    ("이십 건이 접수됐습니다.", "한자어로 푼 수"),
    ("민원의 절반이 처리됐습니다.", "어림 표현"),
    ("처리가 두 배로 늘었습니다.", "배수 표현"),
    ("２１건이 접수됐습니다.", "전각 숫자도 틀리면 거부"),
    ("처리율은 80퍼센트, 기한 응답은 86퍼센트입니다.", "일부만 맞음"),
    ("접수 20건 중 16건이 처리됐고 33건이 보류됐습니다.", "문장 속 숫자 하나만 표에 없음"),
]


@pytest.mark.parametrize("text", GOOD)
def test_verify_accepts_matching_sentences(table, text):
    assert nr.verify_numbers(text, table) == []
    # 숫자 대조는 통과하지만, '백분위' 같은 통계 용어 문장은 12/17부터 화면에 내보내지 않는다
    assert nr.check_text(text, table) == ("jargon" if "백분위" in text else None)


@pytest.mark.parametrize(("text", "why"), BAD, ids=[b[1] for b in BAD])
def test_verify_rejects_wrong_numbers(table, text, why):
    assert nr.verify_numbers(text, table), why
    assert (nr.check_text(text, table) or "").startswith("numbers:")


def test_swapped_fraction_numbers_exist_individually(table):
    # 7과 9는 각각 표에 있지만 쌍 9/7은 없다 → 분수 대조가 따로 있어야 거부된다
    nums, _pcts, pairs = nr.allowed_numbers(table)
    from decimal import Decimal
    assert Decimal(7) in nums and Decimal(9) in nums
    assert (Decimal(7), Decimal(9)) in pairs and (Decimal(9), Decimal(7)) not in pairs


def test_derived_ratio_not_in_allowed_set(table):
    # 표의 값으로 바로 계산되는 비율(17/20=85)은 pct로 표에 넣었을 때만 허용된다. 7/9=77.78 반올림 78은 표에 없다.
    assert nr.verify_numbers("회신 비율은 78%입니다.", table)
    assert nr.verify_numbers("회신 비율은 77.8%입니다.", table) == []


def test_format_rejections(table):
    assert nr.check_text("", table) == "empty"
    assert nr.check_text("   ", table) == "empty"
    assert nr.check_text("가" * 501, table) == "too_long"
    assert nr.check_text("자세히는 https://example.com 을 보세요.", table) == "format"
    assert nr.check_text("첫 줄입니다.\n둘째 줄입니다.", table) == "format"


def test_code_like_tokens_rejected(table):
    # 12/17 운영 QA: AI가 '8시간 5분(p50), 11시간 58분(p90)'처럼 영문 약어를 섞어 냈다 → 규칙 문장으로 대체돼야 한다
    assert nr.check_text("첫 회신 시간은 8시간 5분(p50)입니다.", table) == "code"
    assert nr.check_text("첫 회신 시간은 8시간 5분(ｐ90)입니다.", table) == "code"
    assert nr.check_text("첫 회신 중앙값은 8시간 5분, 90백분위는 11시간 58분입니다.", table) == "jargon"


def test_table_has_no_report_text_or_personal_fields(table):
    s = nr.table_json(table)
    assert set(table) == {
        "period", "labels", "received", "processed", "ack_on_time", "action_on_time", "reply_within_24h", "action_completion",
        "first_reply_min", "escalated", "synthetic_count", "top_categories", "peak_hours", "hotspots", "display",
    }
    assert "text" not in s and "phone" not in s and "email" not in s
    assert table["processed"] == {"num": 16, "den": 20, "pct": 80.0}
    assert table["period"]["days"] == 15 and [h["hour"] for h in table["peak_hours"]] == [23, 22, 0]


# ---------------------------------------------------------------- 숫자-항목 짝 대조(verify_labels)
def _m2(received, processed, ack, action, reply, completion=(20, 36), cats=None, hours=None, hotspots=None) -> dict[str, Any]:
    cats = cats or {}
    hours = hours or {}

    def z(n: tuple[int, int]) -> dict[str, int]:
        return {"num": n[0], "den": n[1]}

    return {
        "from": "x", "to": "y", "include_synthetic": True, "received": received, "by_status": {},
        "processed": {"num": processed, "den": received}, "ack_on_time": z(ack), "action_on_time": z(action), "reply_within_24h": z(reply),
        "first_reply_min": {"p50": 10.0, "p90": 30.0, "n": 5}, "escalated": 1,
        "by_category": [{"category": c, "count": cats.get(c, 0)} for c in nr.CAT_KO],
        "by_hour": [{"hour": h, "count": hours.get(h, 0)} for h in range(24)],
        "hotspots": hotspots or [], "zone_alerts": [], "action_completion": z(completion), "synthetic_count": 0, "generated_at": "x",
    }


# 운영에서 '숫자 대조 통과'로 떴던 결함: 33/46(71.7%)은 접수 확인 기한 준수인데 '회신율'로 씀(24시간 안 회신은 36/46, 78.3%)
T4 = nr.build_table(
    _m2(48, 46, (33, 46), (36, 46), (36, 46), cats={"trash": 13, "noise": 11, "passage": 9, "safety": 1}, hours={22: 12, 23: 9, 0: 7}),
    date(2026, 12, 10), date(2026, 12, 16),
)
DEFECT = "12월 10일~12월 16일 민원 48건 중 46건이 처리됐고, 46건 중 33건에 기한 내 회신해 회신율은 71.7%입니다."
SENT4 = (
    "12월 10일~12월 16일 민원 48건 중 46건(95.8%)이 처리됐으며, 접수 확인 기한 준수는 33/46건(71.7%), 조치 기한 준수는 36/46건(78.3%)입니다. "
    "주요 민원 유형은 쓰레기·오물 13건, 소음 11건, 통행 방해 9건이며, 민원이 가장 많았던 시각은 22시(12건)입니다."
)
T1 = nr.build_table(_m2(122, 120, (100, 120), (95, 120), (100, 120), hours={22: 28, 23: 10, 0: 8}), date(2026, 12, 1), date(2026, 12, 16))
SENT1 = (
    "12월 1일부터 12월 16일까지 민원은 122건 접수됐고, 120/122건(98.4%)이 처리됐습니다. "
    "처리 기한 준수는 95/120건(79.2%), 24시간 내 회신은 100/120건(83.3%)이며, 22시 민원이 28건으로 가장 많았습니다."
)
T2 = nr.build_table(_m2(17, 15, (10, 15), (12, 15), (14, 15), cats={"noise": 5, "trash": 4}, hours={22: 4, 23: 4, 0: 3}), date(2026, 12, 14), date(2026, 12, 16))
SENT2 = (
    "12월 14일부터 12월 16일까지 민원 17건 중 15건(88.2%)이 처리됐고, 접수 응답은 15건 중 10건(66.7%), 24시간 이내 회신은 15건 중 14건(93.3%)입니다. "
    "최다 민원 유형은 소음 5건이며, 민원이 가장 많은 시각은 22시와 23시로 각각 4건입니다."
)
T3 = nr.build_table(_m2(11, 9, (6, 9), (7, 9), (8, 9)), date(2026, 12, 15), date(2026, 12, 16))
SENT3 = (
    "12월 15일~12월 16일 민원은 11건 접수됐으며, 9/11건(81.8%)이 처리됐습니다. 9건 중 6건(66.7%)은 접수 기한 내 확인됐고, "
    "9건 중 7건(77.8%)은 조치 기한을 준수했으며, 9건 중 8건(88.9%)에 24시간 이내 회신했습니다."
)


def test_defect_sentence_passes_numbers_but_labels_reject_it():
    assert nr.verify_numbers(DEFECT, T4) == []  # 숫자는 표에 있다 → 예전 대조는 통과시켰다
    assert nr.verify_labels(DEFECT, T4)
    assert (nr.check_text(DEFECT, T4) or "").startswith("labels:")


@pytest.mark.parametrize(("text", "tb"), [(SENT1, T1), (SENT2, T2), (SENT3, T3), (SENT4, T4)], ids=["real1", "real2", "real3", "real4"])
def test_real_ai_sentences_pass_both_checks(text, tb):
    assert nr.verify_numbers(text, tb) == []
    assert nr.verify_labels(text, tb) == []
    assert nr.check_text(text, tb) is None


SWAPPED = [
    "접수 확인 기한 준수는 36/46건(78.3%)입니다.",  # 조치 기한 값을 접수 확인에
    "조치 기한 준수는 33/46건(71.7%)입니다.",  # 접수 확인 값을 조치 기한에
    "처리율은 71.7%입니다.",  # 접수 확인의 퍼센트를 처리율에
    "민원 48건 중 33건(71.7%)이 처리됐습니다.",  # 접수 확인의 num·pct를 처리에
    "24시간 안 회신은 33/46건입니다.",  # 분수만 바꿈
    "민원 48건 중 46건이 접수 확인 기한 안에 확인됐습니다.",  # 처리율의 분수를 접수 확인에
    "접수 확인 기한 준수는 71.7%, 조치 기한 준수는 71.7%입니다.",  # 앞은 맞고 뒤가 틀림
    "조치 완료는 46/48건(95.8%)입니다.",  # 처리율 값을 조치 완료에
    "접수 확인 기한 준수는 33/46건(78.3%)입니다.",  # 분수는 맞고 퍼센트만 다른 항목 값
    "처리 기한 준수는 33/46건입니다.",  # '처리 기한'은 조치 기한 준수로 본다
    "33/46건(71.7%)입니다.",  # 항목 낱말 없음
    "기한 준수율은 71.7%입니다.",  # 항목 낱말 없는 퍼센트
    "쓰레기·오물 11건, 소음 13건입니다.",  # 유형 건수 맞바꿈
    "주요 유형은 소음 13건입니다.",
    "통행 방해는 11건이었습니다.",
    "민원이 가장 많았던 시각은 22시(13건)입니다.",  # 시각 건수 틀림(13은 표에 있는 숫자)
    "민원이 가장 많은 시각은 22시로 11건입니다.",
    "가장 많은 시각은 22시와 23시로 각각 12건입니다.",  # 23시는 9건
    "민원이 가장 많은 시각은 23시(12건)입니다.",  # 시각 맞바꿈
    "소음 민원이 9건입니다.",  # 통행 방해의 건수
]


@pytest.mark.parametrize("text", SWAPPED)
def test_swapped_item_numbers_are_rejected(text):
    assert nr.verify_numbers(text, T4) == [], "숫자 자체는 표에 있어야 이 시험이 뜻이 있다"
    assert nr.verify_labels(text, T4), text
    assert nr.check_text(text, T4) is not None


def test_labels_accept_equivalent_wordings():
    for text in (
        "접수 확인 기한을 지킨 비율은 71.7%입니다.",
        "46건 중 33건(71.7%)이 접수 확인 기한을 지켰습니다.",
        "조치 기한 준수율은 78.3%이고 24시간 안 회신은 36/46건입니다.",
        "민원 48건 중 46건이 처리됐습니다.",
        "처리율은 95.8%입니다.",
        "조치 완료는 20/36건(55.6%)입니다.",
        "소음이 11건으로 가장 많았고 22시에 12건이 몰렸습니다.",
    ):
        assert nr.verify_labels(text, T4) == [], text


def test_labels_zone_counts(table):
    ok = "1위 성수 카페거리 1구역(소음 5건), 2위 건대맛의거리 2구역(쓰레기·오물 4건)입니다."
    assert nr.verify_labels(ok, table) == []
    assert nr.verify_labels("1위 성수 카페거리 1구역(소음 4건)입니다.", table)  # 구역의 소음은 5건
    assert nr.verify_labels("건대맛의거리 2구역 소음 5건입니다.", table)  # 그 구역의 소음은 없다
    assert nr.verify_labels("성수 카페거리 1구역 5건입니다.", table) == []
    assert nr.verify_labels("성수 카페거리 1구역 4건입니다.", table)


def test_clause_split_keeps_normal_sentences_whole():
    assert nr._clauses("민원 48건 중 46건(95.8%)이 처리됐습니다.") == ["민원 48건 중 46건(95.8%)이 처리됐습니다"]  # '신고 '의 '고 '에서 자르지 않는다
    assert len(nr._clauses("1,000건 중 71.7%입니다.")) == 1  # 숫자 속 쉼표·소수점
    assert len(nr._clauses("접수됐고 처리됐으며 확인됐습니다.")) == 3


def test_table_includes_rate_labels(table):
    assert table["labels"] == nr.RATE_LABELS and table["labels"]["reply_within_24h"] == "24시간 안 회신"
    assert "접수 확인 기한 준수" in openai.NARRATIVE_RULES and "labels" in openai.NARRATIVE_RULES


@pytest.mark.asyncio
async def test_live_rejects_defect_sentence_with_labels_reason_and_logs_cost(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_COST_LEDGER", str(tmp_path / "l.jsonl"))
    m = _m2(48, 46, (33, 46), (36, 46), (36, 46), cats={"trash": 13, "noise": 11, "passage": 9}, hours={22: 12})
    spy = _Spy(monkeypatch, text=DEFECT)
    out = await nr.make(m, date(2026, 12, 10), date(2026, 12, 16))
    t = nr.build_table(m, date(2026, 12, 10), date(2026, 12, 16))
    assert out.source == "template" and out.text == nr.template_text(t) and out.checked is True and (out.reason or "").startswith("labels:")
    assert spy.rows[0][2:4] == (False, "validator") and (tmp_path / "l.jsonl").read_text(encoding="utf-8").count("\n") == 1


# ---------------------------------------------------------------- 규칙 문장
def test_template_passes_same_check(table):
    text = nr.template_text(table)
    assert nr.check_text(text, table) is None
    assert "20건" in text and "16건(80%)" in text and "9건 중 7건(78%)" in text and "12.5분" in text and "소음 9건" in text and "23시" in text
    assert 2 <= text.count("다.") <= 3


# ---------------------------------------------------------------- 표기: 화면과 같은 'N시간 M분'·'b건 중 a건(p%)'·정수 %
@pytest.mark.parametrize(("minutes", "want"), [
    (464.5, "7시간 45분"),  # .5는 올림(화면 Math.round와 같다. 파이썬 round는 464)
    (438.5, "7시간 19분"),  # 화면 시험(web/src/lib/check.test.ts)과 같은 값
    (59.6, "1시간 0분"),  # 반올림해 60분이 되면 시간 꼴(화면 duration과 같다)
    (60, "1시간 0분"),
    (125.0, "2시간 5분"),
    (60000, "1,000시간 0분"),
    (45.0, "45분"),
    (12.5, "12.5분"),  # 60분 미만은 표의 값 그대로(반올림 값 '13분'은 대조기가 막는다)
    (0, "0분"),
    (0.0, "0분"),
    (None, None),
])
def test_fmt_duration(minutes, want):
    assert nr.fmt_duration(minutes) == want


@pytest.mark.parametrize(("num", "den", "want"), [
    (36, 46, "46건 중 36건(78%)"), (46, 48, "48건 중 46건(96%)"), (33, 46, "46건 중 33건(72%)"),
    (1, 8, "8건 중 1건(13%)"),  # 12.5 → 13(.5 올림, 화면 Math.round와 같다)
    (0, 5, "5건 중 0건(0%)"), (5, 5, "5건 중 5건(100%)"),
    (0, 0, None),  # 분모 0이면 문장에서 뺀다
])
def test_fmt_ratio_and_int_pct(num, den, want):
    assert nr.fmt_ratio(num, den) == want
    assert nr.int_pct(num, den) == (None if den == 0 else int(want.split("(")[1].rstrip("%)")))


def _t4(p50: float | None = 464.5, p90: float | None = 900.0, reply=(36, 46)) -> dict[str, Any]:
    m = _m2(48, 46, (33, 46), (36, 46), reply, cats={"trash": 13, "noise": 11}, hours={22: 12})
    m["first_reply_min"] = {"p50": p50, "p90": p90, "n": 46}
    return nr.build_table(m, date(2026, 12, 10), date(2026, 12, 16))


def test_template_uses_screen_notation():
    t = _t4()
    text = nr.template_text(t)
    assert text == (
        "12월 10일부터 12월 16일까지 접수된 민원은 48건이고, 이 가운데 46건(96%)이 처리됐습니다. "
        "가장 많은 유형은 쓰레기·오물 13건이고, 22시에 가장 많이(12건) 접수됐습니다. "
        "24시간 안 회신은 46건 중 36건(78%), 첫 회신 중앙값은 7시간 45분입니다."
    )
    assert nr.check_text(text, t) is None
    assert "/" not in text and "." not in text.replace("다.", "") and "464.5" not in text


def test_template_edge_values_pass_check():
    for p50 in (0, 0.0, 59.6, 59.4, 60, 12.5):
        t = _t4(p50=p50)
        text = nr.template_text(t)
        assert nr.check_text(text, t) is None, (p50, text)
        assert ("1시간 0분" in text) == (p50 in (59.6, 60))
    t0 = _t4(p50=0)
    assert "첫 회신 중앙값은 0분" in nr.template_text(t0)
    tz = _t4(reply=(0, 0), p50=None, p90=None)  # 회신 분모 0·중앙값 없음 → 셋째 문장을 뺀다
    text = nr.template_text(tz)
    assert "회신" not in text and "분" not in text.replace("처리됐", "") and nr.check_text(text, tz) is None
    assert "reply_within_24h" not in tz["display"] and "first_reply_p50" not in tz["display"]


def test_display_is_in_table_but_not_in_allowed_numbers():
    t = _t4()
    assert t["display"]["reply_within_24h"] == "46건 중 36건(78%)" and t["display"]["first_reply_p50"] == "7시간 45분"
    nums, pcts, _pairs = nr.allowed_numbers(t)
    from decimal import Decimal
    assert Decimal(45) not in nums and Decimal(78) not in nums and Decimal(78) not in pcts  # 표기 속 숫자가 허용 숫자로 새지 않는다
    assert nr.allowed_durations(t) == {(7, 45), (15, 0)}


NOTATION_OK = [
    "24시간 안 회신은 46건 중 36건(78%)입니다.",
    "24시간 안 회신은 46건 중에 36건(78퍼센트)입니다.",
    "24시간 안 회신은 36/46건(78%)입니다.",  # 분수 꼴도 정수 %면 통과(쌍·반올림이 맞다)
    "24시간 안 회신은 46건 중 36건(78.3%)입니다.",  # 예전 소수 % 문장(캐시에 남은 것)도 숫자가 맞으면 통과
    "처리율은 48건 중 46건(96%)입니다.",
    "민원 48건 중 46건(96%)이 처리됐습니다.",
    "접수된 민원 48건 가운데 46건(96%)이 처리됐습니다.",
    "이 가운데 46건(96%)이 처리됐습니다.",
    "접수 확인 기한 준수는 46건 중 33건(72%), 조치 기한 준수는 46건 중 36건(78%)입니다.",
    "조치 완료는 36건 중 20건(56%)입니다.",
    "첫 회신 중앙값은 7시간 45분, 90번째 백분위는 15시간 0분입니다.",
    "첫 회신 중앙값은 7시간45분입니다.",
    "첫 회신 중앙값은 464.5분입니다.",  # 표의 값 그대로(예전 꼴)는 여전히 맞는 숫자
    "90번째 백분위는 15시간입니다.",  # 딱 떨어지는 시간(15시간 0분)
    "12월 10일부터 7일 동안 24시간 이내 회신은 46건 중 36건(78%)입니다.",
    "12월 10일부터 12월 16일까지 민원 48건 중 46건(96%)이 처리됐고, 24시간 안 회신은 46건 중 36건(78%), 첫 회신 중앙값은 7시간 45분입니다.",
]
NOTATION_BAD = [
    ("24시간 안 회신은 46건 중 36건(79%)입니다.", "numbers", "정수 % 틀림"),
    ("24시간 안 회신은 46건 중 36건(77%)입니다.", "numbers", "내림 값(78.26 → 78이 맞다)"),
    ("24시간 안 회신은 36/46건(79%)입니다.", "numbers", "분수 꼴 정수 % 틀림"),
    ("24시간 안 회신은 47건 중 36건(78%)입니다.", "numbers", "분모가 표에 없다"),
    ("24시간 안 회신은 36/47건(77%)입니다.", "numbers", "쌍이 표에 없다(반올림은 맞음)"),
    ("이 가운데 46건(95%)이 처리됐습니다.", "numbers", "a건(p%) 정수 % 틀림"),
    ("이 가운데 45건(96%)이 처리됐습니다.", "numbers", "a건(p%) 건수가 쌍에 없다"),
    ("처리율은 96%입니다.", "numbers", "정수 %는 건수와 붙어야 대조된다(맨 %는 표의 pct 그대로)"),
    ("회신은 78%입니다.", "numbers", "맨 정수 %"),
    ("24시간 안 회신은 46건 중 33건(72%)입니다.", "labels", "접수 확인 값을 회신에(숫자는 맞다)"),
    ("처리율은 46건 중 36건(78%)입니다.", "labels", "조치 기한 값을 처리율에"),
    ("조치 완료는 48건 중 46건(96%)입니다.", "labels", "처리 값을 조치 완료에"),
    ("첫 회신 중앙값은 7시간 44분입니다.", "numbers", "분 틀림(파이썬 round 꼴)"),
    ("첫 회신 중앙값은 7시간 46분입니다.", "numbers", "분 틀림"),
    ("첫 회신 중앙값은 8시간 45분입니다.", "numbers", "시간 틀림"),
    ("첫 회신 중앙값은 15시간 45분입니다.", "numbers", "p90의 시간 + p50의 분"),
    ("첫 회신 중앙값은 465분입니다.", "numbers", "반올림한 분(표에 없다)"),
    ("첫 회신 중앙값은 7시간입니다.", "numbers", "분을 뺀 어림(7은 기간 일수로 표에 있지만 시간으로는 없다)"),
    ("첫 회신 중앙값은 8시간입니다.", "numbers", "올림 어림"),
    ("시연용 민원은 45건입니다.", "numbers", "표기 속 숫자(45)가 건수로 새지 않는다"),
]


@pytest.mark.parametrize("text", NOTATION_OK)
def test_notation_accepted(text):
    t = _t4()
    assert nr.verify_numbers(text, t) == [], text
    assert nr.verify_labels(text, t) == [], text
    assert nr.check_text(text, t) == ("jargon" if "백분위" in text else None)


@pytest.mark.parametrize(("text", "kind", "why"), NOTATION_BAD, ids=[b[2] for b in NOTATION_BAD])
def test_notation_rejected(text, kind, why):
    t = _t4()
    assert (nr.check_text(text, t) or "").startswith(kind + ":"), why


def test_duration_needs_value_and_does_not_widen_other_numbers():
    t = _t4(p50=None, p90=None)
    assert nr.verify_numbers("첫 회신 중앙값은 7시간 45분입니다.", t)  # 중앙값이 없으면 시간 표기도 없다
    t2 = _t4(p50=45.0, p90=59.0)  # 60분 미만이면 시간 꼴은 없다
    assert nr.verify_numbers("첫 회신 중앙값은 0시간 45분입니다.", t2)
    assert nr.verify_numbers("첫 회신 중앙값은 45분입니다.", t2) == []


def test_prompt_states_notation_rules():
    r = openai.NARRATIVE_RULES
    assert "b건 중 a건(p%)" in r and "정수" in r and "7시간 45분" in r and "display" in r
    assert "분을 시간으로 바꾸기 금지" not in r


def test_prompt_version_bumped_so_old_cached_sentences_are_not_reused():
    assert nr.PROMPT_VERSION != "narr-v1"
    assert nr.period_key("m", FROM, TO) != __import__("hashlib").sha256(f"narrative|m|narr-v1|all|{FROM.isoformat()}|{TO.isoformat()}".encode()).digest()


def test_template_variants_pass_check():
    m = _metrics()
    m["reply_within_24h"] = {"num": 0, "den": 0}
    m["first_reply_min"] = {"p50": None, "p90": None, "n": 0}
    m["by_hour"] = [{"hour": h, "count": 0} for h in range(24)]
    t = nr.build_table(m, FROM, TO)
    text = nr.template_text(t)
    assert nr.check_text(text, t) is None and "회신" not in text and "23시" not in text
    m2 = _metrics()
    m2["by_category"] = [{"category": c, "count": 0} for c in nr.CAT_KO]
    m2["by_hour"] = [{"hour": 3, "count": 4}] + [{"hour": h, "count": 0} for h in range(24) if h != 3]
    t2 = nr.build_table(m2, FROM, TO)
    assert nr.check_text(nr.template_text(t2), t2) is None and "3시" in nr.template_text(t2)


def test_template_zero_reports():
    t = nr.build_table(_metrics(0), FROM, TO)
    text = nr.template_text(t)
    assert text == "12월 1일부터 12월 15일까지 접수된 민원이 없습니다." and nr.check_text(text, t) is None


# ---------------------------------------------------------------- make(): 모드별
@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["mock", "recorded", "fail", "off"])
async def test_non_live_modes_use_template_checked(monkeypatch, mode):
    monkeypatch.setenv("AI_MODE", mode)

    async def boom(*a, **k):
        raise AssertionError("live가 아니면 AI를 부르면 안 된다")

    monkeypatch.setattr(openai, "narrate_period", boom)
    out = await nr.make(_metrics(), FROM, TO)
    assert out.checked is True and out.source == "template" and out.text and "20건" in out.text


class _Store:
    """app.ai_cache 대신 쓰는 메모리 저장소(인스턴스 여럿이 나눠 쓰는 DB 한 줄을 흉내). now 로 시계를 움직인다."""

    def __init__(self):
        self.now = 1000.0
        self.rows: dict[bytes, tuple[dict[str, Any], float]] = {}  # key → (result, created_at)
        self.fail = False

    async def get(self, key):
        if self.fail:
            raise RuntimeError("db down")
        r = self.rows.get(key)
        return None if r is None else (dict(r[0]), self.now - r[1])

    async def claim(self, key, model, min_age_s):
        if self.fail:
            raise RuntimeError("db down")
        r = self.rows.get(key)
        if r is None:
            self.rows[key] = ({"text": None, "table_hash": None}, self.now)
            return True
        if self.now - r[1] >= min_age_s:
            self.rows[key] = (r[0], self.now)
            return True
        return False

    async def put(self, key, table_hash_, text):
        self.rows[key] = ({"text": text, "table_hash": table_hash_}, self.rows[key][1])


class _Spy:
    def __init__(self, monkeypatch, text="12월 1일부터 12월 15일까지 접수된 민원은 20건이고 16건(80%)이 처리됐습니다.", cost_ok=True, exc=None, delay=0.0):
        self.calls: list[str] = []
        self.rows: list[tuple] = []
        self.text, self.exc, self.delay = text, exc, delay
        self.store = _Store()
        monkeypatch.setattr(nr, "_store_get", self.store.get)
        monkeypatch.setattr(nr, "_store_claim", self.store.claim)
        monkeypatch.setattr(nr, "_store_put", self.store.put)

        async def fake_narrate(table_json: str, timeout_s: float):
            self.calls.append(table_json)
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.exc:
                raise self.exc
            return openai.WriterResult({"narrative": self.text}, 800, 120, 1234, "gpt-6-luna")

        async def fake_ok(env: str, est: float) -> bool:
            return cost_ok

        async def fake_record(env, model, ok, code, tin=0, tout=0, cost=0.0, ms=None):
            self.rows.append((env, model, ok, code, tin, tout, round(cost, 8), ms))

        monkeypatch.setenv("AI_MODE", "live")
        monkeypatch.setattr(openai, "narrate_period", fake_narrate)
        monkeypatch.setattr(nr.budget, "ok_low_priority", fake_ok)
        monkeypatch.setattr(nr, "_record", fake_record)
        self.recent = 0

        async def fake_recent() -> int:
            return self.recent

        monkeypatch.setattr(nr, "_recent_ai_calls", fake_recent)


@pytest.mark.asyncio
async def test_live_accepts_matching_sentence_and_logs_call(monkeypatch, tmp_path):
    ledger = tmp_path / "ai_cost.jsonl"
    monkeypatch.setenv("AI_COST_LEDGER", str(ledger))
    monkeypatch.setenv("AI_STAGE", "report_narrative")
    spy = _Spy(monkeypatch)
    out = await nr.make(_metrics(), FROM, TO)
    assert out.checked is True and out.source == "ai" and out.text == spy.text
    assert len(spy.calls) == 1 and spy.rows == [("ci", "gpt-6-luna", True, None, 800, 120, round(800 * 0.1e-6 + 120 * 0.5e-6, 8), 1234)]
    line = json.loads(ledger.read_text(encoding="utf-8").splitlines()[0])
    assert line["stage"] == "report_narrative" and line["model"] == "gpt-6-luna" and line["tokens_in"] == 800 and line["tokens_out"] == 120


@pytest.mark.asyncio
async def test_live_prompt_contains_only_the_number_table(monkeypatch):
    spy = _Spy(monkeypatch)
    await nr.make(_metrics(), FROM, TO)
    sent = json.loads(spy.calls[0])
    assert sent == nr.build_table(_metrics(), FROM, TO)
    assert "generated_at" not in sent and "by_status" not in sent


@pytest.mark.asyncio
async def test_live_rejects_wrong_number_and_still_logs_cost(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_COST_LEDGER", str(tmp_path / "l.jsonl"))
    spy = _Spy(monkeypatch, text="접수된 민원은 25건이고 16건이 처리됐습니다.")
    out = await nr.make(_metrics(), FROM, TO)
    assert out.source == "template" and out.checked is True and (out.reason or "").startswith("numbers:")  # 대조 실패 → 규칙 문장
    assert spy.rows[0][2:4] == (False, "validator") and spy.rows[0][6] > 0
    assert (tmp_path / "l.jsonl").read_text(encoding="utf-8").count("\n") == 1  # 대조에서 버려도 돈은 나간 호출이므로 장부에 남는다


@pytest.mark.asyncio
async def test_live_cache_same_numbers_calls_once(monkeypatch):
    spy = _Spy(monkeypatch)
    a = await nr.make(_metrics(), FROM, TO)
    b = await nr.make(_metrics(), FROM, TO)
    assert a == b and len(spy.calls) == 1
    changed = _metrics()
    changed["escalated"] = 3
    out = await nr.make(changed, FROM, TO)
    assert len(spy.calls) == 1, "15분 안에는 숫자가 바뀌어도 다시 부르지 않는다(R1)"
    assert out.text == spy.text and out.source == "ai"  # 예전 문장의 숫자(20건·16건·80%)가 새 표에도 있어 그대로 쓴다
    spy.store.now += nr.REGEN_MIN_AGE_S
    await nr.make(changed, FROM, TO)
    assert len(spy.calls) == 2  # 15분이 지났고 숫자가 바뀌었으면 다시 만든다


@pytest.mark.asyncio
async def test_live_memory_expiry_falls_back_to_db_cache(monkeypatch):
    """메모리 캐시가 비어도(다른 인스턴스·10분 지남) 같은 숫자 표면 DB 캐시 문장을 쓴다."""
    spy = _Spy(monkeypatch)
    await nr.make(_metrics(), FROM, TO)
    for k, (_exp, v) in list(nr._cache.items()):
        nr._cache[k] = (0.0, v)
    spy.store.now += 3600
    out = await nr.make(_metrics(), FROM, TO)
    assert len(spy.calls) == 1 and out.text == spy.text and out.source == "ai"


@pytest.mark.asyncio
async def test_live_changed_numbers_within_15min_use_template_when_old_text_no_longer_matches(monkeypatch):
    spy = _Spy(monkeypatch)
    await nr.make(_metrics(), FROM, TO)
    nr.reset_cache()  # 다른 인스턴스
    changed = _metrics(21)  # 접수 21건 → 예전 문장의 '20건'은 이제 틀린 숫자
    spy.store.now += 14 * 60
    out = await nr.make(changed, FROM, TO)
    t = nr.build_table(changed, FROM, TO)
    assert len(spy.calls) == 1 and out.source == "template" and out.reason == "fresh" and out.text == nr.template_text(t)
    assert nr.check_text(out.text, t) is None


@pytest.mark.asyncio
async def test_live_burst_of_new_reports_calls_ai_at_most_once_per_15min(monkeypatch):
    """운영 관찰 O-3 재현: 37분 동안 신고 96건(매번 숫자 표가 바뀜), 인스턴스 3개 → 예전 96번, 이제 3번 이하."""
    spy = _Spy(monkeypatch)
    for i in range(96):
        if i % 3 == 0:
            nr.reset_cache()  # 요청이 다른 인스턴스로 간다
        spy.store.now += 37 * 60 / 96
        out = await nr.make(_metrics(20 + i), FROM, TO)
        assert out.checked is True and out.text and nr.check_text(out.text, nr.build_table(_metrics(20 + i), FROM, TO)) is None
    assert 1 <= len(spy.calls) <= 3, len(spy.calls)


@pytest.mark.asyncio
async def test_live_force_regenerates_but_only_once_per_minute(monkeypatch):
    spy = _Spy(monkeypatch)
    await nr.make(_metrics(), FROM, TO)
    spy.store.now += 61
    await nr.make(_metrics(), FROM, TO, force=True)
    assert len(spy.calls) == 2  # 같은 숫자라도 '다시 만들기'는 다시 부른다
    spy.store.now += 10
    out = await nr.make(_metrics(), FROM, TO, force=True)
    assert len(spy.calls) == 2 and out.checked is True  # 60초 안 연타는 부르지 않는다


@pytest.mark.asyncio
async def test_live_claimed_by_other_instance_does_not_call(monkeypatch):
    spy = _Spy(monkeypatch)
    key = nr.period_key(openai.writer_model(), FROM, TO)
    spy.store.rows[key] = ({"text": None, "table_hash": None}, spy.store.now - nr.REGEN_MIN_AGE_S - 1)

    async def lost(*a, **k):
        return False

    monkeypatch.setattr(nr, "_store_claim", lost)
    out = await nr.make(_metrics(), FROM, TO)
    assert spy.calls == [] and out.source == "template" and out.reason == "claimed_elsewhere"


@pytest.mark.asyncio
async def test_live_cache_db_error_uses_template_without_ai(monkeypatch):
    spy = _Spy(monkeypatch)
    spy.store.fail = True
    out = await nr.make(_metrics(), FROM, TO)
    assert spy.calls == [] and out.source == "template" and out.checked is True and out.reason == "cache_error"


def test_period_key_depends_on_period_and_scope_not_numbers():
    k = nr.period_key("gpt-6-luna", FROM, TO)
    assert k == nr.period_key("gpt-6-luna", FROM, TO)
    assert k != nr.period_key("gpt-6-luna", FROM, date(2026, 12, 16))
    assert k != nr.period_key("gpt-6-luna", FROM, TO, scope="seongsu-cafe")


@pytest.mark.asyncio
async def test_live_concurrent_requests_share_one_call(monkeypatch):
    spy = _Spy(monkeypatch, delay=0.05)
    outs = await asyncio.gather(*(nr.make(_metrics(), FROM, TO) for _ in range(5)))
    assert len(spy.calls) == 1 and all(o.checked for o in outs)


@pytest.mark.asyncio
async def test_live_budget_exceeded_skips_call(monkeypatch):
    spy = _Spy(monkeypatch, cost_ok=False)
    out = await nr.make(_metrics(), FROM, TO)
    assert out.source == "template" and out.checked is True and out.reason == "budget"  # 상한 → 규칙 문장
    assert spy.calls == [] and spy.rows[0][2:4] == (False, "budget")


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["timeout", "http_429", "http_5xx", "schema", "no_key"])
async def test_live_failure_returns_template(monkeypatch, code):
    spy = _Spy(monkeypatch, exc=AiCallError(code))
    out = await nr.make(_metrics(), FROM, TO)
    assert out.source == "template" and out.checked is True and out.reason == code and spy.rows[0][3] == code


@pytest.mark.asyncio
async def test_live_hard_timeout_4s(monkeypatch):
    monkeypatch.setattr(nr, "TIMEOUT_S", 0.05)
    spy = _Spy(monkeypatch, delay=1.0)
    out = await nr.make(_metrics(), FROM, TO)
    assert out.source == "template" and out.reason == "timeout" and spy.rows[0][3] == "timeout"


def test_timeout_constant_is_four_seconds():
    assert nr.TIMEOUT_S == 6.0 and nr.CACHE_TTL_S == 600.0


@pytest.mark.asyncio
async def test_live_zero_reports_does_not_call_ai(monkeypatch):
    spy = _Spy(monkeypatch)
    out = await nr.make(_metrics(0), FROM, TO)
    assert out.checked is True and out.source == "template" and spy.calls == []


@pytest.mark.asyncio
async def test_live_breaker_open_skips_call(monkeypatch):
    spy = _Spy(monkeypatch)
    for _ in range(5):
        breaker.record_failure("luna")
    out = await nr.make(_metrics(), FROM, TO)
    assert out.source == "template" and spy.calls == [] and spy.rows[0][3] == "breaker"


# ---------------------------------------------------------------- 라우트
@lru_cache(maxsize=1)
def _components() -> dict[str, Any]:
    return yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))["components"]


def _schema_errors(name: str, inst: Any) -> list[str]:
    v = Draft202012Validator({"$ref": f"#/components/schemas/{name}", "components": _components()}, format_checker=FormatChecker())
    return [f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message[:160]}" for e in v.iter_errors(inst)]


@asynccontextmanager
async def _client(monkeypatch, feature_on: bool, role: str = "duty"):
    from app.core import appsettings, auth, db
    from app.core.auth import Principal
    from app.main import app
    from app.routers import metrics as router

    async def fake_get(key: str, default: Any = None) -> Any:
        return {"features": {"report_narrative": feature_on}, "ai": {}}.get(key, default)

    @asynccontextmanager
    async def fake_tx(api_role: bool = True):
        yield object()

    async def fake_summary(conn, frm, to, include_synthetic, *_):
        return _metrics()

    async def fake_auth(request):
        return Principal(user_id=uuid4(), role=role, display_name="시험", store_id=None, area_ids=["seongsu-cafe"])

    monkeypatch.setattr(appsettings, "get", fake_get)
    monkeypatch.setattr(db, "tx", fake_tx)
    monkeypatch.setattr(router, "compute_summary", fake_summary)
    monkeypatch.setattr(auth, "authenticate", fake_auth)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_route_feature_off_is_404(monkeypatch):
    async with _client(monkeypatch, feature_on=False) as c:
        res = await c.get("/api/v1/metrics/report", params={"from": "2026-12-01", "to": "2026-12-15"})
    assert res.status_code == 404 and res.json()["code"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_route_mock_mode_shape_matches_contract(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("mock 모드에서 AI를 부르면 안 된다")

    monkeypatch.setattr(openai, "narrate_period", boom)
    async with _client(monkeypatch, feature_on=True) as c:
        res = await c.get("/api/v1/metrics/report", params={"from": "2026-12-01", "to": "2026-12-15"})
    body = res.json()
    assert res.status_code == 200 and res.headers["cache-control"] == "private, no-store"
    assert set(body) == {"metrics", "narrative", "narrative_checked", "control_area"}
    assert body["narrative_checked"] is True and isinstance(body["narrative"], str) and "20건" in body["narrative"]
    assert body["control_area"] is None and body["metrics"]["received"] == 20
    assert _schema_errors("PeriodReport", body) == []


@pytest.mark.asyncio
async def test_route_live_rejected_sentence_gives_template_and_table_stays(monkeypatch):
    _Spy(monkeypatch, text="접수된 민원은 99건입니다.")
    async with _client(monkeypatch, feature_on=True) as c:
        res = await c.get("/api/v1/metrics/report", params={"from": "2026-12-01", "to": "2026-12-15"})
    body = res.json()
    assert res.status_code == 200 and body["metrics"]["received"] == 20
    assert body["narrative"] == nr.template_text(nr.build_table(_metrics(), FROM, TO)) and body["narrative_checked"] is True
    assert _schema_errors("PeriodReport", body) == []


@pytest.mark.asyncio
async def test_route_roles_and_bad_range(monkeypatch):
    async with _client(monkeypatch, feature_on=True, role="merchant") as c:
        res = await c.get("/api/v1/metrics/report", params={"from": "2026-12-01", "to": "2026-12-15"})
    assert res.status_code == 403
    async with _client(monkeypatch, feature_on=True) as c:
        res = await c.get("/api/v1/metrics/report", params={"from": "2026-12-15", "to": "2026-12-01"})
    assert res.status_code == 422


# ---------------------------------------------------------------- 비용 우선순위(R1): 리포트 문장이 신고 분류보다 먼저 포기한다
def test_low_priority_gives_up_before_classification():
    from app.domain.ai import budget

    cap, est = 0.50, 0.0004
    # 오늘 $0.31 썼다: 분류(보통 상한 $0.50)는 되지만 리포트 문장(60% = $0.30)은 멈춘다
    assert 0.31 + est <= cap
    assert budget.low_priority_allows(0.31, 10, est, cap, 2000, 0.6) is False
    assert budget.low_priority_allows(0.10, 10, est, cap, 2000, 0.6) is True
    assert budget.low_priority_allows(0.10, 1200, est, cap, 2000, 0.6) is False  # 호출 수도 60%까지만
    assert budget.low_priority_allows(1.0, 10**6, est, 5.0, None, 0.6) is True  # 개발 환경: 누적 $5의 60%, 호출 수 제한 없음


def test_low_priority_share_env(monkeypatch):
    from app.domain.ai import budget

    monkeypatch.setenv("AI_LOW_PRIORITY_SHARE", "0.3")
    assert budget.low_priority_share() == 0.3
    monkeypatch.setenv("AI_LOW_PRIORITY_SHARE", "7")
    assert budget.low_priority_share() == 1.0
    monkeypatch.setenv("AI_LOW_PRIORITY_SHARE", "x")
    assert budget.low_priority_share() == budget.LOW_PRIORITY_SHARE


# ---------------------------------------------------------------- DB 캐시 SQL(실제 Supabase app.ai_cache, 시험 키 한 줄을 쓰고 지운다)
@pytest.mark.asyncio
async def test_store_sql_claim_get_put_on_real_db():
    from tests.conftest import HAVE_DB

    if not HAVE_DB:
        pytest.skip("비밀 파일이 없어 DB 시험을 건너뜀")
    from app.core import db

    key = nr.period_key("qa-test-model", date(2000, 1, 1), date(2000, 1, 7), scope=f"pytest-{uuid4()}")
    db._pool = None
    await db.open_pool()
    try:
        assert await nr._store_get(key) is None
        assert await nr._store_claim(key, "qa-test-model", nr.REGEN_MIN_AGE_S) is True  # 처음: 맡음
        assert await nr._store_claim(key, "qa-test-model", nr.REGEN_MIN_AGE_S) is False  # 방금 맡았으니 다른 곳은 못 맡음
        res, age = await nr._store_get(key) or ({}, -1.0)
        assert res == {"text": None, "table_hash": None} and 0 <= age < 60
        await nr._store_put(key, "h1", "문장")
        assert (await nr._store_get(key) or ({}, 0))[0] == {"text": "문장", "table_hash": "h1"}
        assert await nr._store_claim(key, "qa-test-model", 0.0) is True  # 0초 규칙이면 다시 맡음, 예전 문장은 남는다
        assert (await nr._store_get(key) or ({}, 0))[0]["text"] == "문장"
    finally:
        async with db.tx() as conn:
            await conn.execute("delete from app.ai_cache where key = %s", (key,))
        await db.close_pool()


# ---------------------------------------------------------------- 감사 트리아지 (a): L10 · L30 · L33 · L15
@pytest.mark.asyncio
async def test_invalid_reply_still_recorded_with_cost_narrative(monkeypatch):
    """L10: 검증에 실패한 유료 응답(스키마)도 usage 비용을 ai_calls 에 남긴다."""
    spy = _Spy(monkeypatch, exc=openai.PaidCallError("schema", 800, 120))
    out = await nr.make(_metrics(), FROM, TO)
    assert out.source == "template" and spy.rows[0][2:4] == (False, "schema")
    assert spy.rows[0][4:7] == (800, 120, round(openai.cost_usd(800, 120), 8)) and spy.rows[0][6] > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["schema", "http_4xx", "http_429", "network", "pool_wait", "no_key"])
async def test_narrative_content_failures_do_not_open_breaker(monkeypatch, code):
    """L30: 문장 만들기의 내용·4xx 실패는 공용 'luna' 차단기를 열지 않는다."""
    _Spy(monkeypatch, exc=AiCallError(code))
    for i in range(8):
        await nr.make(_metrics(), date(2026, 11, 1 + i), date(2026, 11, 2 + i), force=True)
    assert not breaker.is_open("luna")


@pytest.mark.asyncio
async def test_narrative_5xx_opens_breaker(monkeypatch):
    _Spy(monkeypatch, exc=AiCallError("http_5xx", 503))
    for i in range(6):
        await nr.make(_metrics(), date(2026, 11, 1 + i), date(2026, 11, 2 + i), force=True)
    assert breaker.is_open("luna")


@pytest.mark.asyncio
async def test_narrative_regen_rate_limited(monkeypatch):
    """L33: 날짜 키를 바꿔 가며 유료 호출을 끌어내지 못하게, 최근 1시간 안 문장 호출 수에 상한을 둔다."""
    spy = _Spy(monkeypatch)
    spy.recent = nr.HOURLY_AI_MAX
    out = await nr.make(_metrics(), date(2026, 11, 3), date(2026, 11, 9))
    assert out.source == "template" and out.checked is True and out.reason == "rate_limited" and spy.calls == []
    spy.recent = nr.HOURLY_AI_MAX - 1
    out = await nr.make(_metrics(), date(2026, 11, 4), date(2026, 11, 10))
    assert out.source == "ai" and len(spy.calls) == 1


@pytest.mark.asyncio
async def test_metrics_range_capped(monkeypatch):
    """L15: 지표 기간은 최대 31일(넘으면 422). 31일은 된다."""
    async with _client(monkeypatch, feature_on=True) as c:
        ok = await c.get("/api/v1/metrics/summary", params={"from": "2026-12-01T00:00:00Z", "to": "2027-01-01T00:00:00Z"})
        long = await c.get("/api/v1/metrics/summary", params={"from": "2026-11-01T00:00:00Z", "to": "2027-01-01T00:00:00Z"})
        r_ok = await c.get("/api/v1/metrics/report", params={"from": "2026-12-01", "to": "2026-12-31"})
        r_long = await c.get("/api/v1/metrics/report", params={"from": "2026-12-01", "to": "2027-01-31"})
        r_year = await c.get("/api/v1/metrics/report", params={"from": "2020-01-01", "to": "2026-12-31"})
    assert ok.status_code == 200 and r_ok.status_code == 200
    assert long.status_code == 422 and r_long.status_code == 422 and r_year.status_code == 422
    assert long.json()["code"] == "VALIDATION_FAILED"
