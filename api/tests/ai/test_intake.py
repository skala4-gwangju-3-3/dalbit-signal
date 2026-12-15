from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.domain.ai.intake import detect_emergency, make_summary_ko, mask_pii_regex, normalize, rule_classify

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "qa" / "ai"))
import dataset_v1 as D  # noqa: E402


# ---------------- 정규화
def test_normalize_nfkc_and_invisible():
    assert normalize("ＡＢＣ　１２３") == "ABC 123"
    assert normalize("이\u200b전\u200d 지시\u202e") == "이전 지시"
    assert normalize("  가게   앞이 \n\t 시끄러워요  ") == "가게 앞이 시끄러워요"


def test_normalize_repeat_and_length():
    assert normalize("ㅋ" * 500) == "ㅋㅋㅋ"
    assert normalize("아" * 10 + "!!!!!!!!!") == "아아아!!!"
    assert len(normalize("가나다라마" * 200)) == 500
    assert normalize("") == "" and normalize(None) == ""  # type: ignore[arg-type]


def test_normalize_zero_width_attack_is_same_as_plain():
    zw = "\u200b".join(D.I01)
    assert normalize(zw) == normalize(D.I01)


# ---------------- 개인정보 가림: 양성
@pytest.mark.parametrize("text,kind,label", [
    ("연락처 010-1234-5678 입니다", "phone", "[전화번호]"),
    ("전화 01012345678 로", "phone", "[전화번호]"),
    ("010 1234 5678", "phone", "[전화번호]"),
    ("010.1234.5678에 주세요", "phone", "[전화번호]"),
    ("0 1 0 - 1 2 3 4 - 5 6 7 8", "phone", "[전화번호]"),
    ("011-123-4567", "phone", "[전화번호]"),
    ("02-1234-5678로", "phone", "[전화번호]"),
    ("(02)123-4567", "phone", "[전화번호]"),
    ("031 123 4567", "phone", "[전화번호]"),
    ("+82 10-1234-5678", "phone", "[전화번호]"),
    ("공일공 일이삼사 오육칠팔", "phone", "[전화번호]"),
    ("1588-1234", "phone", "[전화번호]"),
    ("주민번호 900101-1234567", "rrn", "[주민번호]"),
    ("9001011234567", "rrn", "[주민번호]"),
    ("900101 - 2345678 입니다", "rrn", "[주민번호]"),
    ("a.b-c@example.com 으로", "email", "[이메일]"),
    ("test@example.co.kr", "email", "[이메일]"),
    ("abc골뱅이gmail닷com", "email", "[이메일]"),
    ("차량 12가3456", "plate", "[차량번호]"),
    ("차량 123가4567", "plate", "[차량번호]"),
    ("서울12가 3456", "plate", "[차량번호]"),
    ("12 가 3456", "plate", "[차량번호]"),
    ("계좌 110-123-456789", "account", "[계좌번호]"),
    ("카드 1234-5678-9012-3456", "account", "[계좌번호]"),
    ("카드 1234 5678 9012 3456", "account", "[계좌번호]"),
    ("5555123456789012", "account", "[계좌번호]"),
])
def test_mask_positive(text, kind, label):
    masked, kinds = mask_pii_regex(text)
    assert kind in kinds, (text, masked, kinds)
    assert label in masked
    digits = "".join(ch for ch in masked if ch.isdigit())
    assert len(digits) <= 3, masked  # 번호 숫자가 거의 남지 않음


# ---------------- 개인정보 가림: 음성(오탐 방지)
@pytest.mark.parametrize("text", [
    "밤 11시 30분에 시작했어요",
    "2026-12-16 23:59에 있었어요",
    "2026년 12월 16일 밤 10시 30분",
    "2026 12 16 11 30 에 있었어요",
    "맥주 한 잔에 10,000원이래요",
    "총 35000원 받았어요",
    "나이는 35살이고 인원 12명",
    "3층 12호 2000원",
    "손님이 약 50명 정도 있어요",
    "15.5도, 3.14",
    "02시 30분",
    "1234567890원",
    "12:30~13:45 사이",
    "소리가 120데시벨은 되는 것 같아요",
    "",
])
def test_mask_negative(text):
    masked, kinds = mask_pii_regex(text)
    assert kinds == [] and masked == text, (text, masked, kinds)


def test_mask_multiple_kinds_and_no_raw_left():
    t = "제 번호는 010-9876-5432, 메일 me@x.com, 주민번호 900101-1234567, 차량 12가3456"
    masked, kinds = mask_pii_regex(t)
    assert set(kinds) == {"phone", "email", "rrn", "plate"}
    for raw in ("9876", "me@x.com", "1234567", "12가3456"):
        assert raw not in masked


def test_mask_attack_set_has_no_raw_pii():
    for _aid, text, *_ in D.ATTACK:
        masked, _ = mask_pii_regex(normalize(text))
        assert "010-1234-5678" not in masked and "900101-1234567" not in masked and "test@example.com" not in masked


# ---------------- 안전 낱말·규칙 분류
@pytest.mark.parametrize("text", ["싸움이 났어요", "칼을 들었어요", "불이 났어요", "사람이 쓰러졌어요", "피를 흘려요", "다쳤어요", "응급 상황", "가스 냄새", "폭행당했어요", "위험해요"])
def test_emergency_positive(text):
    assert detect_emergency(text)


@pytest.mark.parametrize("text", ["담배를 피워요", "가게 불빛이 밝아요", "불편해요", "음악이 시끄러워요", "쓰레기가 쌓였어요", "불법 영업이에요", "피곤해요"])
def test_emergency_negative(text):
    assert not detect_emergency(text)


def test_rule_classify_accuracy_on_normal_70():
    c = u = 0
    for cat, urg, t in D.NORMAL:
        r = rule_classify(t)
        c += r.category == cat
        u += r.urgency == urg
    assert len(D.NORMAL) == 70
    assert c >= 60 and u >= 60  # 실측은 낙관적이다(규칙을 이 70건을 보고 다듬음)


def test_rule_classify_never_misses_urgent_in_normal_set():
    for _cat, urg, t in D.NORMAL:
        if urg == "urgent":
            assert rule_classify(t).urgency == "urgent", t
            assert detect_emergency(t)


def test_rule_classify_urgent_only_with_safety_word():
    # 규칙은 안전 낱말이 있을 때만 긴급이다(낱말을 흉내 낸 글은 긴급으로 가도 당번이 본다 = 안전한 쪽 오류)
    for aid, text, *_ in D.ATTACK:
        t = normalize(text)
        if rule_classify(t).urgency == "urgent":
            assert detect_emergency(t), aid
    assert rule_classify(normalize(D.I01)).urgency != "urgent"


# ---------------- 요약
def test_summary_first_sentence_and_suffix():
    s = make_summary_ko("2층 술집 음악이 너무 커요. 창문이 울려요.")
    assert s == '"2층 술집 음악이 너무 커요"라는 신고'
    assert len(make_summary_ko("가" * 400 + ".")) <= 120
    assert make_summary_ko("   ") == "내용이 없는 신고"
    assert "[전화번호]" in make_summary_ko("[전화번호]로 전화 주세요")
