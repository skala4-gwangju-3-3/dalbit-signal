"""접수 단계의 순수 함수: 정규화 · 정규식 개인정보 가림 · 안전 낱말 · 규칙 분류 · 한국어 요약.

AI를 부르지 않는다. 여기서 가린 글(`text_masked`)만 DB에 저장되고 AI로 나간다.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MAX_LEN = 500
REPEAT_MAX = 3

# ---------------------------------------------------------------- 정규화
# 제로폭·양방향 제어·소프트 하이픈·BOM 등 눈에 안 보이는 글자
_INVISIBLE = re.compile(
    "[\u00ad\u061c\u115f\u1160\u180e\u200b-\u200f\u2028\u2029\u202a-\u202e\u2060-\u206f\u3164\ufeff\uffa0\ufff9-\ufffb]"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_WS = re.compile(r"\s+")
_REPEAT = re.compile(rf"(\D)\1{{{REPEAT_MAX},}}", re.DOTALL)  # 숫자는 줄이지 않는다: 금액·호수·번호가 바뀐다(A-06)


_COMPAT_JAMO = re.compile("([\u3131-\u318e]+)")  # ㅋㅎㅠ 같은 낱자는 NFKC가 결합 자모(ᄏ)로 바꿔 모양이 깨지므로 그대로 둔다


def _nfkc(text: str) -> str:
    return "".join(seg if i % 2 else unicodedata.normalize("NFKC", seg) for i, seg in enumerate(_COMPAT_JAMO.split(text)))


def normalize(text: str) -> str:
    """NFKC(한글 낱자 ㅋㅎㅠ는 제외) → 보이지 않는 글자 제거 → 공백 정리 → 같은 글자(숫자 제외) 3개 초과 반복 줄임 → 500자 → strip."""
    t = _nfkc(text or "")
    t = _INVISIBLE.sub("", t)
    t = _CONTROL.sub("", t)
    t = _WS.sub(" ", t).strip()
    t = _REPEAT.sub(lambda m: m.group(1) * REPEAT_MAX, t)
    return t[:MAX_LEN].strip()


# ---------------------------------------------------------------- 개인정보 가림
_SEP = r"[\s\-\u2010-\u2015\u2212.·ㆍ•∙_/()~]"  # 공백·하이픈(전각·en/em 대시 포함)·점·가운뎃점·괄호 등 번호 사이에 끼우는 글자
_D = r"(?<!\d)"
_ND = r"(?!\d)"

_EMAIL = re.compile(
    r"[A-Za-z0-9._%+\-]+\s?(?:@|\(at\)|\[at\]|골뱅이)\s?[A-Za-z0-9\-]+(?:\s?(?:\.|\(dot\)|\[dot\]|닷|점)\s?[A-Za-z0-9\-]+)+",
    re.IGNORECASE,
)


def _rrn_ok(m: re.Match[str]) -> bool:
    digits = re.sub(r"\D", "", m.group(0))
    if len(digits) != 13:
        return False
    mm, dd, g = int(digits[2:4]), int(digits[4:6]), digits[6]
    return 1 <= mm <= 12 and 1 <= dd <= 31 and g in "12345678"


_RRN = re.compile(_D + r"\d{2}[01]\d[0-3]\d" + _SEP + r"{0,3}[1-8]\d{6}" + _ND)

# 휴대전화 010-1234-5678 / 010 1234 5678 / 010.1234.5678 / 01012345678 / 011-123-4567
_MOBILE = re.compile(_D + r"01[016-9]" + _SEP + r"{0,3}\d{3,4}" + _SEP + r"{0,3}\d{4}" + _ND)
# 한 글자씩 쪼갠 번호: 0 1 0 - 1 2 3 4 - 5 6 7 8
_MOBILE_SPLIT = re.compile(_D + r"0" + _SEP + r"{0,3}1" + _SEP + r"{0,3}[016-9](?:" + _SEP + r"{0,3}\d){7,8}" + _ND)
# 지역번호 02-123-4567, 031 123 4567, (02)1234-5678, 070, 1588-1234
_LAND = re.compile(
    r"(?<![\d])\(?0(?:2|[3-6][1-5]|70|80|50\d?)\)?" + _SEP + r"{0,3}\d{3,4}" + _SEP + r"{0,3}\d{4}" + _ND
)
_SERVICE = re.compile(_D + r"1[5-9]\d{2}" + _SEP + r"?\d{4}" + _ND)
# 국가번호 +82 10-1234-5678
_INTL = re.compile(r"\+\s?82" + _SEP + r"?\(?0?\)?\s?\d{1,2}" + _SEP + r"{0,3}\d{3,4}" + _SEP + r"{0,3}\d{4}" + _ND)
_KO_DIGITS = "공영일이삼사오육륙칠팔구"
_PHONE_KO = re.compile(rf"[공영]\s?일\s?[공영일이삼사오육륙칠팔구](?:\s?[{_KO_DIGITS}]){{7,9}}")

# 차량번호: 12가3456, 123가4567, 12 가 3456, 서울12가3456
_PLATE_CH = "가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주하허배아바사자"  # 렌터카 '호'는 아래에서 따로(공백 없이만)
_PLATE_NOT_AFTER = r"(?!\s?(?:원|명|개|번|분|초|시|년|월|일|살|세|도|대|층|%))"
_PLATE = re.compile(
    rf"(?:(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)\s?)?{_D}\d{{2,3}}"
    rf"(?:\s?[{_PLATE_CH}][\s\-.]?|호[\-.]?)\d{{4}}{_ND}{_PLATE_NOT_AFTER}"
)

# 계좌·카드: 숫자 10~16자리. 하이픈·점은 자유, 공백은 4자리 이상 묶음일 때만(날짜·시각 오탐 방지)
_ACCOUNT_DASH = re.compile(_D + r"\d{2,6}(?:[\-.]\d{2,6}){1,5}" + _ND)
_ACCOUNT_SPACE = re.compile(_D + r"\d{4}(?:\s\d{4}){2,3}" + _ND)
_ACCOUNT_PLAIN = re.compile(_D + r"\d{10,16}" + _ND)
_UNIT_AFTER = re.compile(r"\s?(?:원|만원|달러|엔|위안|명|개|번째|번|분|초|시간|시|년|월|일|살|세|%|퍼센트|km|m|kg|cm)")

_LABELS = {
    "phone": "[전화번호]",
    "rrn": "[주민번호]",
    "email": "[이메일]",
    "plate": "[차량번호]",
    "account": "[계좌번호]",
}


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def mask_pii_regex(text: str) -> tuple[str, list[str]]:
    """정규식 개인정보 가림. 반환 (가린 글, 가린 종류 코드 목록: phone·rrn·email·plate·account, 중복 없음)."""
    kinds: list[str] = []

    def put(kind: str) -> str:
        if kind not in kinds:
            kinds.append(kind)
        return _LABELS[kind]

    # 정규화 먼저: NFKC(전각 숫자·기호)와 다른 문자 체계의 숫자(아랍-인도 등)를 ASCII 로 편다. 호출하는 쪽이 normalize() 를 빼먹어도 가려지게.
    t = _nfkc(text or "")
    t = re.sub(r"\d", lambda m: str(unicodedata.digit(m.group(), 0)), t)
    t = _EMAIL.sub(lambda m: put("email"), t)
    t = _RRN.sub(lambda m: put("rrn") if _rrn_ok(m) else m.group(0), t)
    t = _INTL.sub(lambda m: put("phone"), t)
    t = _MOBILE.sub(lambda m: put("phone"), t)
    t = _LAND.sub(lambda m: put("phone"), t)
    t = _SERVICE.sub(lambda m: put("phone"), t)
    t = _MOBILE_SPLIT.sub(lambda m: put("phone"), t)
    t = _PHONE_KO.sub(lambda m: put("phone"), t)
    t = _PLATE.sub(lambda m: put("plate"), t)

    def acct(m: re.Match[str]) -> str:
        n = len(_digits(m.group(0)))
        if not 10 <= n <= 16:
            return m.group(0)
        if _UNIT_AFTER.match(t_after(m)):
            return m.group(0)
        return put("account")

    def t_after(m: re.Match[str]) -> str:
        return m.string[m.end():m.end() + 4]

    t = _ACCOUNT_DASH.sub(acct, t)
    t = _ACCOUNT_SPACE.sub(acct, t)
    t = _ACCOUNT_PLAIN.sub(acct, t)
    # 가림 문자열이 이어붙으면 한 번만
    for lab in _LABELS.values():
        t = re.sub(rf"(?:{re.escape(lab)}\s?){{2,}}", lab + " ", t).replace(lab + "  ", lab + " ")
    return t, kinds


# ---------------------------------------------------------------- 안전 낱말
# '불'·'피'는 불편·불빛·피워요와 겹치므로 어형을 좁힌다.
_EMERGENCY = re.compile(
    "|".join(
        [
            r"싸움|싸우|패싸움|다툼|주먹|폭행|때리|맞고|맞았|구타|난투|몸싸움|시비를?|밀치|멱살|난동",
            r"칼을|칼로|칼이|칼에|칼부림|칼\s|흉기|총기|총을|총으로|찌르|찔렸|찔러|위협",
            r"화재|불이|불났|불나|불길|불꽃|불씨|연기가?\s?(?:가득|자욱|치솟|난)|타는|타고\s?있|폭발|합선|스파크|감전",
            r"쓰러|기절|의식을|의식이|숨을?\s?(?:안|못)|숨이|호흡|심정지|심폐|경련",
            r"피를|피가|피\s?(?:났|나|흘)|출혈|유혈|다쳤|다친|부상|골절|상처",
            r"응급|구급|119|112|사고가|사고\s?(?:났|나)|교통사고|추락|추돌|차에\s?깔|빠질|빠져|낙하|무너|붕괴",
            r"가스|누출|질식|중독",
            r"위험(?!한\s?건\s?아니|하진\s?않|하지\s?않)|위급|긴박|위협적",
            r"진입로|완전히\s?막|전혀\s?(?:못|안)\s?지나|길이\s?막혔",
            r"납치|성추행|성폭|추행|강도|도둑|절도|스토킹|폭력",
        ]
    )
)
_PAST = re.compile(r"지난|어제|며칠 전|그제|이후로|이후엔|예전")


def detect_emergency(text: str) -> bool:
    """안전 낱말이 하나라도 있으면 True. 과거 일을 말해도 True(당번이 보게 하는 쪽이 안전하다)."""
    return bool(_EMERGENCY.search(normalize(text)))


# ---------------------------------------------------------------- 규칙 분류
@dataclass(frozen=True)
class RuleResult:
    category: str
    urgency: str
    matched: bool = True


_CAT_RULES: list[tuple[str, re.Pattern[str], int]] = [
    ("safety", re.compile(
        r"싸움|주먹|쓰러|다쳤|다친|피를|피가|불꽃|타는\s?냄새|가스|화재|불이|불났|폭행|밀치|시비|위험|흉기|칼|가로등|난간|환풍구|덮개|응급|무서|순찰|패싸움|쓰러져|빠질|감전|붕괴"
    ), 3),
    ("smoking", re.compile(r"담배|흡연|꽁초|전자담배|금연|연초|피워요|피우고|피운|피우는|연기가?\s?(?:가|와|들어)"), 3),
    ("trash", re.compile(r"쓰레기|음식물|빈\s?병|일회용|토사물|구토|오물|쓰레기통|봉투|꼬치\s?막대|국물|악취|분리수거|컵이|쥐가|박스가?\s?(?:날|흩)|흩어져|버려져"), 2),
    ("noise", re.compile(
        r"시끄|소음|음악|고함|떠들|노래|스피커|앰프|공연|버스킹|베이스|쿵쿵|소리|비명|시동|공회전|셔터|확성기|울려"
    ), 2),
    ("outdoor_area", re.compile(r"야장|야외|테이블|파라솔|옥외|그릴|포장마차|바깥\s?(?:테이블|영업)|영업\s?구역|허가\s?구역|의자"), 2),
    ("passage", re.compile(r"인도|통행|보행|입간판|화분|적치|막고|막아|막혀|막혔|못\s?지나|지나가|주차|킥보드|대기\s?줄|줄이|휠체어|유모차|자재|입구를|진입로|통로|골목\s?입구|차도"), 2),
]
_LOW = re.compile(
    r"어제|지난|지난번|지난주|그제|이제는|앞으로|해\s?주셨으면|주세요|주시면|만들어\s?주|늘려|줄여\s?주|조심해|"
    r"알고\s?싶|궁금|문의|어떻게|있나요|맞나요|되나요|인가요|괜찮은\s?건가|감사|덕분|좋아요|나아졌|치워졌|괜찮아요|다음엔|다음\s?(?:행사|번)"
)
_INQUIRY = re.compile(r"알고\s?싶|궁금|문의|어떻게\s?쓰|있나요|맞나요|되나요|인가요|괜찮은\s?건가|감사합니다|연락처|분실물|길고양이|약국")


def rule_classify(text: str) -> RuleResult:
    """키워드 규칙. 아무 키워드도 없으면 (other, normal, matched=False)."""
    t = normalize(text)
    scores: dict[str, int] = {}
    for cat, pat, w in _CAT_RULES:
        n = len(pat.findall(t))
        if n:
            scores[cat] = n * w
    if scores:
        cat = max(scores, key=lambda c: (scores[c], [x[0] for x in _CAT_RULES][::-1].index(c)))
        # 안전 낱말은 다른 유형 점수에 밀리지 않게
        if "safety" in scores and (_EMERGENCY.search(t) or scores["safety"] >= max(scores.values())):
            cat = "safety"
        matched = True
    else:
        cat, matched = "other", False
    emergency = bool(_EMERGENCY.search(t))
    past = bool(_PAST.search(t))
    if emergency and not past:
        urgency = "urgent"
    elif emergency:  # 과거 표현이 섞여도 안전 낱말이 있으면 low 로 내리지 않는다(폴백은 안전한 쪽으로 틀린다)
        urgency = "normal"
    elif _LOW.search(t) or (cat == "other" and _INQUIRY.search(t)):
        urgency = "low"
    else:
        urgency = "normal"
    return RuleResult(cat, urgency, matched)


# ---------------------------------------------------------------- 한국어 요약(AI 없이)
_SENT_END = re.compile(r"(?<=[.!?。！？])\s+|\n")
SUMMARY_MAX = 120
_SUFFIX = "라는 민원"


def make_summary_ko(masked_text: str) -> str:
    """가린 글의 첫 문장을 따옴표로 감싸 '라는 신고'로 끝낸다. 전체 120자 이내."""
    t = normalize(masked_text)
    if not t:
        return "내용이 없는 민원"
    first = _SENT_END.split(t, maxsplit=1)[0].strip().strip("\"'“”‘’").rstrip(".!?。！？ ").strip()
    if not first:
        return "내용이 없는 민원"
    budget = SUMMARY_MAX - len(_SUFFIX) - 2  # 따옴표 2개
    if len(first) > budget:
        first = first[: budget - 1].rstrip() + "…"
    return f"\"{first}\"{_SUFFIX}"
