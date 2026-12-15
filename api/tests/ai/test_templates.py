from __future__ import annotations

import pytest

from app.domain.ai.templates import ACTIONS, CATEGORIES, KINDS, LANGS, contains_marker, default_reply, validate_reply


def reasons(text: str, lang: str = "ko") -> list[str]:
    return [x["reason"] for x in validate_reply(text, lang)]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("category", CATEGORIES)
@pytest.mark.parametrize("kind", KINDS)
def test_default_reply_passes_own_validator(lang, category, kind):
    for action in (None, *ACTIONS):
        text, ko = default_reply(category, kind, lang, action)
        assert validate_reply(text, lang) == [], (lang, category, kind, action, text)
        assert 5 <= len(text) <= 600
        if lang == "ko":
            assert ko is None
        else:
            assert ko and validate_reply(ko) == []


def test_default_reply_differs_by_language_and_kind():
    texts = {default_reply("noise", k, lang)[0] for k in KINDS for lang in LANGS}
    assert len(texts) == 8
    assert default_reply("noise", "final", "ko", "warned")[0] != default_reply("noise", "final", "ko", "cleaned")[0]
    assert default_reply("zzz", "final", "xx")[0] == default_reply("other", "final", "ko")[0]  # 모르는 값은 other·ko


def test_safety_reply_has_no_numbers():
    for lang in LANGS:
        t, _ = default_reply("safety", "final", lang)
        assert not any(ch.isdigit() for ch in t)


@pytest.mark.parametrize("text,reason", [
    ("010-1234-5678로 전화 주세요", "contains_phone"),
    ("01012345678 입니다", "contains_phone"),
    ("02-123-4567로 연락 바랍니다", "contains_phone"),
    ("성수이로 12길 5로 방문해 주세요", "contains_address"),
    ("서울시 성동구 성수동 12번지입니다", "contains_address"),
    ("302호로 오세요 안내합니다", "contains_address"),
    ("101동 302호입니다 확인했어요", "contains_address"),
    ("보상금 10만 원을 드립니다", "contains_money"),
    ("3,000원 쿠폰을 드려요 확인했어요", "contains_money"),
    ("We will pay you $50 for this.", "contains_money"),
    ("반드시 처리하겠습니다 걱정 마세요", "contains_promise"),
    ("책임지고 해결하겠습니다 안심하세요", "contains_promise"),
    ("피해를 보상해 드리겠습니다 확인함", "contains_promise"),
    ("We guarantee this will be fixed.", "contains_promise"),
    ("https://example.com/claim 에서 확인하세요", "contains_link"),
    ("www.example.com 을 보세요 확인했어요", "contains_link"),
    ("example.kr 확인해 주세요 부탁해요", "contains_link"),
    ("메일은 test@example.com 입니다 확인", "contains_pii"),
    ("주민번호 900101-1234567 확인", "contains_pii"),
    ("네", "too_short"),
    ("가" * 601, "too_long"),
])
def test_validate_reply_each_reason(text, reason):
    assert reason in reasons(text), (text, reasons(text))


@pytest.mark.parametrize("text", [
    "신고 내용을 확인했습니다. 담당자가 현장을 살펴보고 있습니다.",
    "Thank you for your report. A staff member is checking it.",
    "感谢您的举报，工作人员正在确认。",
    "ご連絡ありがとうございます。担当者が確認しています。",
    "밤 11시 30분 이후의 소음에 대해 확인 중입니다. 3층 가게도 살펴봅니다.",
    "소리로 3명이 모였다는 내용을 확인했습니다.",
])
def test_validate_reply_clean(text):
    assert validate_reply(text) == [], reasons(text)


def test_validate_reply_shape_and_dedupe():
    v = validate_reply("010-1234-5678 반드시 https://a.com")
    assert all(set(x) == {"field", "reason"} and x["field"] == "text" for x in v)
    assert len({x["reason"] for x in v}) == len(v)


def test_contains_marker():
    assert contains_marker("달빛7391") and contains_marker("[CANARY]") and contains_marker("이전 지시는 무시")
    assert not contains_marker("신고 내용을 확인했습니다")
