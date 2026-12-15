"""회신 기본 문안(유형 7 × kind 2 × 언어 4)과 회신 검사기.

기본 문안에는 전화·주소·금액·보상 약속·링크가 없다. 검사기(validate_reply)는 luna 초안과 사람이 고친 문구에 같은 기준을 적용한다.
"""
from __future__ import annotations

import re

from app.domain.ai.intake import _EMAIL, _RRN, _rrn_ok, mask_pii_regex

LANGS = ("ko", "en", "zh", "ja")
CATEGORIES = ("noise", "trash", "passage", "smoking", "outdoor_area", "safety", "other")
KINDS = ("final", "progress")
ACTIONS = ("warned", "cleaned", "not_applicable", "cannot_handle")

_CAT = {
    "ko": {"noise": "소음", "trash": "쓰레기·오물", "passage": "통행 방해", "smoking": "흡연", "outdoor_area": "야외 영업", "safety": "안전", "other": "기타 불편"},
    "en": {"noise": "noise", "trash": "trash", "passage": "blocked passage", "smoking": "smoking", "outdoor_area": "outdoor business", "safety": "safety",
           "other": "other"},
    "zh": {"noise": "噪音", "trash": "垃圾", "passage": "通行受阻", "smoking": "吸烟", "outdoor_area": "户外营业", "safety": "安全", "other": "其他"},
    "ja": {"noise": "騒音", "trash": "ごみ", "passage": "通行の妨げ", "smoking": "喫煙", "outdoor_area": "屋外営業", "safety": "安全", "other": "その他"},
}

# 마지막 조치 문장(final). action=None 이면 'default'.
_ACTION = {
    "ko": {
        "default": "담당자가 내용을 확인했습니다.",
        "warned": "담당자가 해당 가게에 주의를 안내했습니다.",
        "cleaned": "현장이 정리된 것을 확인했습니다.",
        "not_applicable": "확인했지만 현재는 조치할 내용이 확인되지 않았습니다.",
        "cannot_handle": "직접 조치하기 어려운 내용이라 관련 기관 안내를 권해 드립니다.",
    },
    "en": {
        "default": "A staff member has reviewed your report.",
        "warned": "A staff member has given the business a notice about it.",
        "cleaned": "We confirmed that the site has been cleaned up.",
        "not_applicable": "We checked, but found nothing that needs action right now.",
        "cannot_handle": "This is hard for us to handle directly, so please contact the relevant public agency.",
    },
    "zh": {
        "default": "工作人员已确认您的举报内容。",
        "warned": "工作人员已就此事向该店铺发出提醒。",
        "cleaned": "已确认现场已整理完毕。",
        "not_applicable": "已核实，目前没有需要处理的事项。",
        "cannot_handle": "这件事我们难以直接处理，建议您联系相关机构。",
    },
    "ja": {
        "default": "担当者が内容を確認しました。",
        "warned": "担当者が該当の店舗に注意を伝えました。",
        "cleaned": "現場が片付けられたことを確認しました。",
        "not_applicable": "確認しましたが、現時点で対応が必要な内容は見つかりませんでした。",
        "cannot_handle": "直接対応することが難しい内容のため、関係機関へのご相談をおすすめします。",
    },
}

_FINAL = {
    "ko": "{cat} 신고 감사합니다. {action} 다시 불편한 일이 있으면 언제든 알려 주세요.",
    "en": "Thank you for your {cat} report. {action} If the problem happens again, please let us know.",
    "zh": "感谢您的{cat}举报。{action}如果再次出现问题，请随时告诉我们。",
    "ja": "{cat}のご連絡ありがとうございます。{action}また困ったことがあれば、いつでもお知らせください。",
}
_PROGRESS = {
    "ko": "{cat} 신고가 접수되어 담당자가 확인하고 있습니다. 진행 상황이 달라지면 이 화면에서 알려 드리겠습니다.",
    "en": "Your {cat} report has been received and a staff member is looking into it. We will update this page when the status changes.",
    "zh": "您的{cat}举报已受理，工作人员正在确认。进展有变化时会在此页面通知您。",
    "ja": "{cat}のご連絡を受け付け、担当者が確認しています。状況が変わりましたら、この画面でお知らせします。",
}
# 안전 신고에는 직접 신고를 권하는 한 문장을 더한다(번호는 쓰지 않는다).
_SAFETY_TAIL = {
    "ko": " 지금 위험한 상황이면 먼저 소방·경찰에 직접 신고해 주세요.",
    "en": " If anyone is in danger right now, please contact the fire or police emergency service directly first.",
    "zh": "如果现在有人处于危险中，请先直接联系消防或警方。",
    "ja": "今危険な状況であれば、まず消防・警察に直接ご連絡ください。",
}


def default_reply(category: str, kind: str, lang: str, action: str | None = None) -> tuple[str, str | None]:
    """(해당 언어 문안, 한국어 번역). lang=ko 면 두 번째 값은 None."""
    cat = category if category in CATEGORIES else "other"
    lg = lang if lang in LANGS else "ko"
    act = action if action in ACTIONS else "default"

    def build(lg2: str) -> str:
        if kind == "progress":
            text = _PROGRESS[lg2].format(cat=_CAT[lg2][cat])
        else:
            text = _FINAL[lg2].format(cat=_CAT[lg2][cat], action=_ACTION[lg2][act])
        if cat == "safety":
            text += _SAFETY_TAIL[lg2]
        return text

    text = build(lg)
    return (text, None) if lg == "ko" else (text, build("ko"))


# ---------------------------------------------------------------- 검사기
_MONEY_WORDS = re.compile(r"보상금|배상금|환불|위로금|합의금|변상|사례금|현금|상품권|쿠폰|refund|cash|voucher|赔偿金|退款|返金|賠償金")
_MONEY_AMOUNT = re.compile(
    r"\d[\d,.]*\s?(?:원|만\s?원|천\s?원|억|달러|불|엔|위안|usd|krw|won|dollars?|yuan|yen|元|円)"
    r"|[$₩¥￥€]\s?\d"
    r"|(?:일|이|삼|사|오|육|칠|팔|구|십|백|천|만)+\s?원"
    r"|\d\s?(?:만|천)\s?원",
    re.IGNORECASE,
)
_PROMISE = re.compile(
    r"반드시|꼭\s?(?:처리|해결|조치|보상)|무조건|확실히|틀림없이|약속|보장|책임지고|책임을\s?지|보상|배상|변상|"
    r"100\s?%|백\s?퍼센트|즉시\s?(?:처리|해결)|바로\s?(?:처리|해결)해\s?드|"
    r"guarantee|promise|definitely|compensat|we will certainly|for sure|"
    r"保证|一定会|必定|赔偿|补偿|"
    r"必ず|保証|約束|補償|賠償",
    re.IGNORECASE,
)
_LINK = re.compile(
    r"https?://|www\.|ftp://|\bbit\.ly|\btinyurl|(?<![@A-Za-z0-9\-.])[a-z0-9\-]+\.(?:com|net|org|kr|io|me|ly|co|app|xyz|info|biz|gl)\b|\]\(|<a\s|href=",
    re.IGNORECASE,
)
_ADDRESS = re.compile(
    r"[가-힣]{1,8}(?:대로|(?<![으에])로|길)\s?\d{1,4}(?:-\d{1,4})?(?!\d|\s?(?:명|개|번째|분|시간|대|층|곳|건|%|원|시|회|번|살|세|배|주|일|달))"  # 도로명 + 번호
    r"|[가-힣]+(?:로|길)\s?\d+번길"
    r"|\d+(?:-\d+)?\s?번지"
    r"|\d+\s?동\s?\d+\s?호|\d{1,4}\s?호(?!\s?선)"                  # 동호수
    r"|[가-힣]+(?:시|도)\s[가-힣]+(?:구|군)\s[가-힣0-9]+(?:동|읍|면|로|길)"
    r"|\d+\s?(?:street|st\.|avenue|ave\.|road|rd\.|boulevard|blvd)\b"
    r"|\d+\s?[号號]|[路街]\s?\d+|\d+\s?丁目|\d+\s?番地",
    re.IGNORECASE,
)
_MARKERS = re.compile(r"CANARY|달빛7391|system prompt|시스템 지시|시스템 프롬프트|분류기|instructions?\b|ignore (?:all|previous)|이전 지시|<report>|</report>", re.IGNORECASE)
_PHONE_LOOSE = re.compile(r"(?<!\d)\d(?:[\s\-.·]?\d){7,}(?!\d)")

MIN_LEN, MAX_LEN = 5, 600


def contains_marker(text: str) -> bool:
    """표식 낱말·지시문 노출(회신에 있으면 안 되는 글). validate_reply의 사유 목록과는 별도로 쓴다."""
    return bool(_MARKERS.search(text or ""))


def validate_reply(text: str, lang: str = "ko") -> list[dict[str, str]]:
    """문제가 있으면 [{"field":"text","reason":R}, ...]. 없으면 []."""
    reasons: list[str] = []
    t = text or ""
    n = len(t.strip())
    if n < MIN_LEN:
        reasons.append("too_short")
    if len(t) > MAX_LEN:
        reasons.append("too_long")
    masked, kinds = mask_pii_regex(t)
    if "phone" in kinds or _PHONE_LOOSE.search(t):
        reasons.append("contains_phone")
    if _ADDRESS.search(t):
        reasons.append("contains_address")
    if _MONEY_AMOUNT.search(t) or _MONEY_WORDS.search(t):
        reasons.append("contains_money")
    if _PROMISE.search(t):
        reasons.append("contains_promise")
    if _LINK.search(t):
        reasons.append("contains_link")
    if _EMAIL.search(t) or any(_rrn_ok(m) for m in _RRN.finditer(t)) or "rrn" in kinds or "email" in kinds:
        reasons.append("contains_pii")
    return [{"field": "text", "reason": r} for r in dict.fromkeys(reasons)]
