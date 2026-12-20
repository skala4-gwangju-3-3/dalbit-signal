"""기간 리포트 문장. 숫자는 DB(compute_summary), 문장은 luna. 문장 속 숫자가 표와 하나라도 다르면 버린다.

흐름: compute_summary 결과 → build_table(숫자 표, 신고 원문·개인정보 없음) → make()
- live: 메모리 캐시(같은 숫자 표) → DB 캐시(app.ai_cache, 같은 기간·같은 범위 한 줄) → 낮은 우선순위 비용 상한 → luna(6초)
  → check_text 통과분만 AI 문장.
- 다시 만드는 조건: 그 기간 문장을 마지막으로 만든 지 15분이 지났고 숫자가 바뀌었을 때, 또는 force(직원 '다시 만들기', 60초에 1번).
  15분 안에 숫자가 바뀌면 AI를 부르지 않는다: 예전 AI 문장이 새 표로도 대조를 통과하면 그대로, 아니면 규칙 문장.
  인스턴스가 여럿이어도 DB 한 줄을 '맡기'(claim)한 한 곳만 부른다. 예전에는 신고 1건마다 인스턴스별로 다시 불렀다(37분에 96번).
- 비용: 리포트 문장은 하루 상한의 일부(budget.ok_low_priority)만 쓴다 → 상한 가까이에서는 신고 분류보다 먼저 포기한다.
- live가 아님(mock·recorded·fail·off) 또는 신고 0건: 표의 숫자를 그대로 넣은 규칙 문장(template). 같은 대조를 통과해야 내보낸다.
- AI 실패(시간 초과·상한·차단기·형식 오류·대조 실패)와 DB 캐시 오류는 규칙 문장으로 대체한다(reason에 이유). 표는 그대로 나간다.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters import openai
from app.adapters.jev import AiCallError
from app.core import db
from app.domain.ai import breaker, budget, ledger
from app.domain.ai import mode as ai_mode

log = logging.getLogger("dalbit.ai")

TIMEOUT_S = 6.0  # 운영 실측 luna 1.9~3.8초(4초 제한이면 절반 가까이 아슬아슬) → 6초
CACHE_TTL_S = 600.0  # 메모리: 같은 숫자 표의 AI 문장은 10분 동안 DB도 보지 않는다
REGEN_MIN_AGE_S = 900.0  # DB: 같은 기간 문장은 마지막 생성(시도) 뒤 15분이 지나야 다시 만든다
FORCE_MIN_AGE_S = 60.0  # '다시 만들기'(force)도 60초에 1번까지
PROMPT_VERSION = "narr-v2"  # v2: 'b건 중 a건(p%)'·정수 %·'N시간 M분' 표기. 버전이 바뀌면 DB 캐시 키도 바뀌어 옛 문장을 다시 쓰지 않는다(행은 지우지 않는다).
SCOPE = "all"  # 리포트는 지금 전체 범위(control_area 없음). 상권별 리포트가 생기면 여기에 상권 id를 넣는다.
CACHE_MAX = 64
MAX_LEN = 500  # 계약 maxLength 800보다 훨씬 짧게
CAT_KO = {"noise": "소음", "trash": "쓰레기·오물", "passage": "통행 방해", "smoking": "흡연", "outdoor_area": "야외 영업", "safety": "안전", "other": "기타"}


@dataclass(frozen=True)
class Narrative:
    text: str | None
    checked: bool
    source: str  # template | ai | none
    reason: str | None = None  # 문장이 없을 때 이유(로그·시험용). 응답에는 싣지 않는다.


# ---------------------------------------------------------------- 표기(화면 web/src/lib/time.ts duration·ops 카드 Math.round와 같은 규칙)
def int_pct(num: int, den: int) -> int | None:
    """정수 %(반올림, .5는 올림 = JS Math.round). 분모 0이면 None."""
    if den <= 0:
        return None
    return (200 * num + den) // (2 * den)


def _round_min(minutes: float | int) -> int:
    return int(Decimal(repr(minutes)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def fmt_duration(minutes: float | int | None) -> str | None:
    """분 → 사람이 읽는 시간. 반올림해 60분 이상이면 'N시간 M분'(464.5→'7시간 45분', 59.6→'1시간 0분'),
    60분 미만이면 표의 값 그대로 'M분'(45.0→'45분', 12.5→'12.5분', 0→'0분'). None이면 None.
    60분 미만을 반올림하지 않는 이유: 대조기가 표에 없는 반올림 값('12.5분'을 '13분'으로)을 막는다(기존 시험)."""
    if minutes is None:
        return None
    m = _round_min(minutes)
    if m >= 60:
        return f"{m // 60:,}시간 {m % 60}분"
    return f"{_fmt(minutes)}분"


def fmt_ratio(num: int, den: int) -> str | None:
    """'b건 중 a건(p%)', p는 정수. 분모 0이면 None(문장에서 뺀다)."""
    p = int_pct(num, den)
    return None if p is None else f"{den}건 중 {num}건({p}%)"


def _display(table: dict[str, Any]) -> dict[str, str]:
    """AI가 계산하지 않고 그대로 옮겨 쓰는 표기. 대조기는 이 값을 허용 숫자에 넣지 않고(_walk가 건너뜀) 형식별 규칙으로 따로 본다."""
    out: dict[str, str] = {}
    for k in RATE_LABELS:
        s = fmt_ratio(table[k]["num"], table[k]["den"])
        if s is not None:
            out[k] = s
    for q in ("p50", "p90"):
        s = fmt_duration(table["first_reply_min"][q])
        if s is not None:
            out[f"first_reply_{q}"] = s
    return out


# ---------------------------------------------------------------- 숫자 표
def _rate(num: int, den: int) -> dict[str, Any]:
    return {"num": num, "den": den, "pct": round(num / den * 100, 1) if den > 0 else None}


def _md(d: date) -> dict[str, int]:
    return {"year": d.year, "month": d.month, "day": d.day}


def build_table(m: dict[str, Any], frm: date, to: date) -> dict[str, Any]:
    """AI에 보내는 숫자 표. 비율(pct)은 여기서 코드가 계산해 넣는다(AI가 계산하지 않게). 신고 원문·개인정보는 없다."""
    cats = sorted((c for c in m["by_category"] if c["count"] > 0), key=lambda c: (-c["count"], c["category"]))
    hours = sorted((h for h in m["by_hour"] if h["count"] > 0), key=lambda h: (-h["count"], h["hour"]))[:3]
    fr = m["first_reply_min"]
    table: dict[str, Any] = {
        "period": {"from": _md(frm), "to": _md(to), "days": (to - frm).days + 1},
        "labels": RATE_LABELS,  # 비율 항목 이름: 문장에서 이 이름으로 불러야 숫자-항목 짝 대조를 통과한다
        "received": m["received"],
        "processed": _rate(m["processed"]["num"], m["received"]),
        "ack_on_time": _rate(m["ack_on_time"]["num"], m["ack_on_time"]["den"]),
        "action_on_time": _rate(m["action_on_time"]["num"], m["action_on_time"]["den"]),
        "reply_within_24h": _rate(m["reply_within_24h"]["num"], m["reply_within_24h"]["den"]),
        "action_completion": _rate(m["action_completion"]["num"], m["action_completion"]["den"]),
        "first_reply_min": {"p50": fr["p50"], "p90": fr["p90"], "n": fr["n"]},
        "escalated": m["escalated"],
        "synthetic_count": m["synthetic_count"],
        "top_categories": [{"category": CAT_KO.get(c["category"], c["category"]), "count": c["count"]} for c in cats[:3]],
        "peak_hours": [{"hour": h["hour"], "label": f"{h['hour']}시", "count": h["count"]} for h in hours],
        "hotspots": [
            {"rank": i + 1, "zone": str(h.get("zone_name") or h.get("zone_id")), "category": CAT_KO.get(str(h["category"]), str(h["category"])), "count": h["count"]}
            for i, h in enumerate(m["hotspots"][:3])
        ],
    }
    table["display"] = _display(table)  # 문장에 쓸 표기(비율·시간). 숫자 대조의 허용 숫자에는 들어가지 않는다.
    return table


def table_json(table: dict[str, Any]) -> str:
    return json.dumps(table, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def table_hash(table: dict[str, Any], label: str = "") -> str:
    return hashlib.sha256(f"{label}|{table_json(table)}".encode()).hexdigest()


# ---------------------------------------------------------------- 숫자 대조
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_FRAC_RE = re.compile(rf"(?<![\d/.,])({_NUM})\s*/\s*({_NUM})(?!\d|\.\d)")
_PCT_RE = re.compile(rf"(?<![\d.,])({_NUM})\s*(?:%|％|퍼센트|프로)")
_NUM_RE = re.compile(rf"(?<![\d.,])({_NUM})")
_DIGITS_RE = re.compile(r"\d+")
_INT = r"\d{1,3}(?:,\d{3})+|\d+"
_PCT_INT_TAIL = r"\s*\(\s*(?P<tp>\d+)\s*(?:%|퍼센트|프로)\s*\)"
# 정수 %는 건수와 붙어 있을 때만 받는다(건수로 반올림을 다시 계산해 볼 수 있으니까). 맨 퍼센트('78%')는 표의 pct 그대로여야 한다.
_INT_PCT_RES = (
    re.compile(rf"(?<![\d.,/])(?P<den>{_NUM})\s*건\s*(?:중에서|중에|중|가운데)\s*(?P<num>{_NUM})\s*건{_PCT_INT_TAIL}"),  # b건 중 a건(p%)
    re.compile(rf"(?<![\d.,/])(?P<num>{_NUM})\s*/\s*(?P<den>{_NUM})\s*건?{_PCT_INT_TAIL}"),  # a/b건(p%)
    re.compile(rf"(?<![\d.,/])(?P<num>{_NUM})\s*건{_PCT_INT_TAIL}"),  # a건(p%)
)
_DUR_RE = re.compile(rf"(?<![\d.,])(?P<h>{_INT})\s*시간\s*(?P<m>\d{{1,2}})\s*분(?!위)")  # N시간 M분
_HOURS_ONLY_RE = re.compile(rf"(?<![\d.,])(?P<h>{_NUM})\s*시간(?!\s*\d)")  # 분 없이 'N시간': 항목 이름('24시간 안 회신')이나 딱 떨어지는 시간만
# 한글로 풀어 쓴 수·어림 표현은 대조할 수 없으니 막는다(프롬프트에도 쓰지 말라고 했다).
_KO_NUM_RE = re.compile(
    r"(?<![가-힣])(?:한|두|세|네|석|넉|다섯|여섯|일곱|여덟|아홉|열|스물|스무|서른|마흔|쉰)\s?(?:건|번|곳|개|명|시간|차례|가지|군데|배|분)"
    r"|(?<![가-힣])(?:[일이삼사오육칠팔구]?[십백천만][일이삼사오육칠팔구십백천만]*|영|[일이삼사오육칠팔구]{2,})\s?(?:건|퍼센트|프로|분(?!위)|시간|%|명|곳)"
    r"|절반|반절|과반|곱절|\d\s?배"
)


def _dec(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", "")).normalize()
    except InvalidOperation:
        return None


def _walk(o: Any, nums: set[Decimal], pcts: set[Decimal], pairs: set[tuple[Decimal, Decimal]], key: str = "") -> None:
    if isinstance(o, bool) or o is None:
        return
    if isinstance(o, int | float):
        v = _dec(repr(o))
        if v is not None:
            nums.add(v)
            if key == "pct":
                pcts.add(v)
    elif isinstance(o, str):
        for d in _DIGITS_RE.findall(o):
            nums.add(Decimal(d).normalize())
    elif isinstance(o, dict):
        if "num" in o and "den" in o and isinstance(o["num"], int) and isinstance(o["den"], int):
            pairs.add((Decimal(o["num"]).normalize(), Decimal(o["den"]).normalize()))
        for k, v in o.items():
            if k == "display":  # 표기 문자열(예: '7시간 45분'의 7·45)은 허용 숫자에 넣지 않는다 → verify_numbers가 형식별로 본다
                continue
            for d in _DIGITS_RE.findall(str(k)):  # 키 이름 속 숫자(reply_within_24h → 24)
                nums.add(Decimal(d).normalize())
            _walk(v, nums, pcts, pairs, str(k))
    elif isinstance(o, list | tuple):
        for v in o:
            _walk(v, nums, pcts, pairs, key)


def allowed_numbers(table: dict[str, Any]) -> tuple[set[Decimal], set[Decimal], set[tuple[Decimal, Decimal]]]:
    """(허용 숫자, 허용 퍼센트, 허용 분수 쌍). 표에 들어 있는 값만. 표의 값으로 새로 계산한 값은 넣지 않는다."""
    nums: set[Decimal] = set()
    pcts: set[Decimal] = set()
    pairs: set[tuple[Decimal, Decimal]] = set()
    _walk(table, nums, pcts, pairs)
    return nums, pcts, pairs


def allowed_durations(table: dict[str, Any]) -> set[tuple[int, int]]:
    """'N시간 M분'으로 허용하는 (N, M): 표의 첫 회신 p50·p90을 반올림해 60분 이상인 것만. 다른 숫자 집합에는 넣지 않는다."""
    fr = table.get("first_reply_min") or {}
    out: set[tuple[int, int]] = set()
    for q in ("p50", "p90"):
        v = fr.get(q)
        if isinstance(v, int | float) and not isinstance(v, bool):
            m = _round_min(v)
            if m >= 60:
                out.add((m // 60, m % 60))
    return out


def _as_int(d: Decimal | None) -> int | None:
    return int(d) if d is not None and d == d.to_integral_value() else None


def _int_pct_ok(num: Decimal | None, den: Decimal | None, tp: Decimal | None, pairs: set[tuple[Decimal, Decimal]]) -> bool:
    """정수 % tp가 표의 분수 쌍(num/den)을 반올림한 값과 같은가. den이 없으면('a건(p%)') num이 같은 쌍 가운데 하나라도 맞으면 된다."""
    n, p = _as_int(num), _as_int(tp)
    if n is None or p is None:
        return False
    if den is not None:
        d = _as_int(den)
        return d is not None and (num, den) in pairs and int_pct(n, d) == p
    return any(a == num and int_pct(n, int(b)) == p for a, b in pairs if b == b.to_integral_value())


def verify_numbers(text: str, table: dict[str, Any]) -> list[str]:
    """문장 속 숫자 중 표에 없는 것의 목록(비어 있으면 통과).

    - 분수 'a/b'는 표의 num/den 쌍과 같아야 한다.
    - 퍼센트 'n%'는 표의 pct 값과 같아야 한다(건수와 같은 값이어도 퍼센트로는 안 된다).
    - 나머지 숫자(정수·소수·'n건')는 표에 나온 어떤 값과 같아야 한다.
    - 한글로 푼 수·'절반' 같은 어림 표현은 대조할 수 없어 거부한다.
    """
    nums, pcts, pairs = allowed_numbers(table)
    durs = allowed_durations(table)
    t = unicodedata.normalize("NFKC", text)
    bad: list[str] = []
    for m in _KO_NUM_RE.finditer(t):
        bad.append(f"ko:{m.group(0)}")

    def _take(rx: re.Pattern[str], s: str, check: Any) -> str:
        def sub(m: re.Match[str]) -> str:
            if not check(m):
                bad.append(m.group(0).strip())
            return " "
        return rx.sub(sub, s)

    # 'N시간 M분'은 첫 회신 p50·p90을 화면 규칙으로 바꾼 값과 같아야 한다(틀리면 거부)
    t = _take(_DUR_RE, t, lambda m: (int(m.group("h").replace(",", "")), int(m.group("m"))) in durs)
    # 분 없는 'N시간'은 어림('7시간 45분'을 '7시간')일 수 있다 → 항목 이름 속 시간(24) 또는 'N시간 0분'인 값만
    label_hours = {Decimal(d) for v in RATE_LABELS.values() for d in re.findall(r"(\d+)시간", v)}
    t = _take(_HOURS_ONLY_RE, t, lambda m: _dec(m.group("h")) in label_hours or (_as_int(_dec(m.group("h"))), 0) in durs)
    # 정수 %가 붙은 비율: 쌍과 반올림이 맞으면 통째로 통과. 안 맞으면 지우지 않고 아래 예전 대조에 맡긴다(예전에 통과하던 것만 통과).
    for rx in _INT_PCT_RES:
        t = rx.sub(lambda m: " " if _int_pct_ok(_dec(m["num"]), _dec(m["den"]) if m.groupdict().get("den") else None, _dec(m["tp"]), pairs)
                   else m.group(0), t)
    t = _take(_FRAC_RE, t, lambda m: (_dec(m.group(1)), _dec(m.group(2))) in pairs)
    t = _take(_PCT_RE, t, lambda m: _dec(m.group(1)) in pcts)
    t = _take(_NUM_RE, t, lambda m: _dec(m.group(1)) in nums)
    return bad


# ---------------------------------------------------------------- 숫자-항목 짝 대조
# 숫자가 표에 있어도 다른 항목 이름에 붙으면(33/46건은 접수 확인 기한 준수인데 '회신율'로 씀) 틀린 뜻이다.
# 문장을 절로 나눠, 한 절 안의 분수·퍼센트는 그 절의 항목 낱말이 가리키는 항목 값과, 유형·시각 건수는 표의 그 유형·시각 건수와 같아야 한다.
RATE_LABELS = {
    "processed": "처리율",
    "ack_on_time": "접수 확인 기한 준수",
    "action_on_time": "조치 기한 준수",
    "reply_within_24h": "24시간 안 회신",
    "action_completion": "조치 완료",
}
# 앞에 있는 것이 먼저 맞는다(같은 자리에서 더 긴 말부터): '조치 완료'·'조치 기한'·'처리 기한'이 '처리'보다 먼저.
_ITEM_PATTERNS = (
    ("action_completion", r"조치\s*완료|이행|조치율|완료율"),
    ("action_on_time", r"조치\s*기한|처리\s*기한|기한\s*내\s*조치"),
    ("ack_on_time", r"접수\s*(?:확인|응답|기한)|확인|열람"),
    ("reply_within_24h", r"회신|답변|답장"),
    ("processed", r"처리"),
)
_ITEM_RE = re.compile("|".join(f"(?P<{k}>{p})" for k, p in _ITEM_PATTERNS))
_TYPE_PATTERNS = (
    ("trash", r"쓰레기\s*[·・/]?\s*오물|쓰레기|오물"),
    ("passage", r"통행\s*방해|통행"),
    ("outdoor_area", r"야외\s*영업"),
    ("noise", r"소음"),
    ("smoking", r"흡연"),
    ("safety", r"안전"),
    ("other", r"기타"),
)
_TYPE_RE = re.compile("|".join(f"(?P<{k}>{p})" for k, p in _TYPE_PATTERNS))
_HOUR_RE = re.compile(r"(?<![\d.,])(\d{1,2})\s*시(?!간)")
_COUNT_RE = re.compile(r"(?<![\d.,/])(\d+)\s*건")
_PCT_UNIT = r"(?:%|퍼센트|프로)"
_PCT_TAIL = rf"(?:\s*\(\s*(?P<tp>{_NUM})\s*{_PCT_UNIT}\s*\))?"
_RATIO_RES = (  # 앞에 있는 것이 먼저(같은 글자를 두 번 먹지 않게 먹은 자리는 비운다)
    re.compile(rf"(?<![\d.,/])(?P<den>{_NUM})\s*건\s*(?:중에서|중에|중|가운데)\s*(?P<num>{_NUM})\s*건{_PCT_TAIL}"),  # b건 중 a건(p%)
    re.compile(rf"(?<![\d.,/])(?P<num>{_NUM})\s*/\s*(?P<den>{_NUM})(?!\d|\.\d)\s*건?{_PCT_TAIL}"),  # a/b건(p%)
    re.compile(rf"(?<![\d.,/])(?P<num>{_NUM})\s*건\s*\(\s*(?P<tp>{_NUM})\s*{_PCT_UNIT}\s*\)"),  # a건(p%)
    re.compile(rf"(?<![\d.,])(?P<tp>{_NUM})\s*{_PCT_UNIT}"),  # p%
)
# 절 나누기: 쉼표·마침표·세미콜론, '며 '·'지만 '·'면서 ' 같은 연결 어미, 과거형 뒤 '고 '('신고 48건'의 '고 '는 나누지 않는다). 숫자 사이 쉼표·소수점은 나누지 않는다.
_CLAUSE_SPLIT = re.compile(
    r"(?<=[었았했됐였이하되])고\s+|(?:며|지만|면서|는데|으나|으며)\s+|[;；]|(?<!\d)[,，.。]|[,，.。](?!\d)"
)


def _clauses(t: str) -> list[str]:
    return [c for c in _CLAUSE_SPLIT.split(t) if c and c.strip()]


def _same(a: Decimal | None, b: Any) -> bool:
    return a is not None and b is not None and a == _dec(repr(b) if isinstance(b, float) else str(b))


def _pct_same(p: Decimal | None, r: dict[str, Any]) -> bool:
    """항목의 pct(소수 한 자리) 그대로이거나, 정수 %이면 그 항목 num/den을 화면 규칙으로 반올림한 값."""
    if _same(p, r.get("pct")):
        return True
    n, den, pi = r.get("num"), r.get("den"), _as_int(p)
    return pi is not None and isinstance(n, int) and isinstance(den, int) and int_pct(n, den) == pi


def _eat_ratios(s: str) -> tuple[str, list[tuple[int, str, Decimal | None, Decimal | None, Decimal | None]]]:
    """절에서 비율 표현(분수·'b건 중 a건'·'a건(p%)'·'p%')을 (자리, 원문, num, den, pct)로 뽑고 그 자리는 비운다."""
    found: list[tuple[int, str, Decimal | None, Decimal | None, Decimal | None]] = []

    def eat(m: re.Match[str]) -> str:
        g = m.groupdict()
        found.append((m.start(), m.group(0).strip(), _dec(g["num"]) if g.get("num") else None, _dec(g["den"]) if g.get("den") else None,
                      _dec(g["tp"]) if g.get("tp") else None))
        return " " * len(m.group(0))

    for rx in _RATIO_RES:
        s = rx.sub(eat, s)
    return s, found


def verify_labels(text: str, table: dict[str, Any]) -> list[str]:
    """숫자-항목 짝이 틀린 곳의 목록(비어 있으면 통과). verify_numbers와 함께 통과해야 문장을 내보낸다.

    - 비율 항목 낱말(처리·접수 확인 기한·조치 기한·24시간 안 회신·조치 완료)이 있는 절의 분수 a/b·'b건 중 a건'·'a건(p%)'·'p%'는
      그 항목의 num/den/pct와 같아야 한다. 항목 낱말이 없는데 분수·퍼센트가 있으면 거부한다.
    - '소음 11건' 같은 유형 건수와 '22시(12건)' 같은 시각 건수는 표의 그 유형·시각 건수와 같아야 한다.
    """
    t = unicodedata.normalize("NFKC", text)
    rates = {k: table[k] for k in RATE_LABELS if isinstance(table.get(k), dict)}
    cat_key = {ko: k for k, ko in CAT_KO.items()}
    top = {cat_key.get(c["category"], c["category"]): c["count"] for c in table.get("top_categories", [])}
    peak = {h["hour"]: h["count"] for h in table.get("peak_hours", [])}
    hs_zone: dict[str, set[int]] = {}
    hs_zone_cat: dict[tuple[str, str], set[int]] = {}
    for h in table.get("hotspots", []):
        hs_zone.setdefault(h["zone"], set()).add(h["count"])
        hs_zone_cat.setdefault((str(h["zone"]), str(cat_key.get(h["category"], h["category"]))), set()).add(h["count"])
    zone_re = re.compile("|".join(re.escape(z) for z in sorted(hs_zone, key=len, reverse=True))) if hs_zone else None
    bad: list[str] = []
    for clause in _clauses(t):
        s = clause
        zones: list[tuple[int, str]] = []
        if zone_re is not None:
            for m in zone_re.finditer(s):
                zones.append((m.start(), m.group(0)))
            s = zone_re.sub(lambda m: " " * len(m.group(0)), s)
        # 1) 비율(분수·퍼센트)
        s, ratios = _eat_ratios(s)
        items = [(m.start(), m.lastgroup or "") for m in _ITEM_RE.finditer(s)]
        for pos, snippet, num, den, pct in ratios:
            before = [k for p, k in items if p < pos]
            after = [k for p, k in items if p > pos]
            key = before[-1] if before else (after[0] if after else None)
            if key is None or key not in rates:
                bad.append(f"ratio-no-item:{snippet}")
                continue
            r = rates[key]
            ok = (num is None or _same(num, r.get("num"))) and (den is None or _same(den, r.get("den"))) and (pct is None or _pct_same(pct, r))
            if not ok:
                bad.append(f"ratio-mismatch:{snippet}!={RATE_LABELS[key]}")
        # 2) 유형·시각·구역 건수: 건수는 그 앞에 붙은 같은 종류 항목들(연속)에 매긴다('22시와 23시로 각각 4건')
        events: list[tuple[int, str, str]] = [(p, "zone", z) for p, z in zones]
        events += [(m.start(), "type", m.lastgroup or "") for m in _TYPE_RE.finditer(s)]
        events += [(m.start(), "hour", m.group(1)) for m in _HOUR_RE.finditer(s)]
        events += [(m.start(), "count", m.group(1)) for m in _COUNT_RE.finditer(s)]
        events.sort(key=lambda e: e[0])
        pending: list[tuple[str, str]] = []
        for _p, kind, val in events:
            if kind != "count":
                pending.append((kind, val))
                continue
            n = int(val)
            if pending:
                last = pending[-1][0]
                run = [v for k, v in pending if k == last]
                zs = [v for k, v in pending if k == "zone"]
                for v in run:
                    if last == "hour":
                        if peak.get(int(v)) != n:
                            bad.append(f"hour:{v}시={n}건")
                    elif last == "type":
                        allowed = set().union(*(hs_zone_cat.get((z, v), set()) for z in zs)) if zs else ({top[v]} if v in top else set())
                        if n not in allowed:
                            bad.append(f"type:{CAT_KO.get(v, v)}={n}건")
                    elif n not in hs_zone.get(v, set()):
                        bad.append(f"zone:{v}={n}건")
            pending = []
    return bad


def check_text(text: str | None, table: dict[str, Any]) -> str | None:
    """형식(길이·줄바꿈·링크) + 숫자 대조 + 숫자-항목 짝 대조. 통과하면 None, 아니면 이유."""
    if not text or not text.strip():
        return "empty"
    if len(text) > MAX_LEN:
        return "too_long"
    if "\n" in text or "http" in text.lower() or "@" in text or "<" in text:
        return "format"
    if re.search(r"[A-Za-z]\d", unicodedata.normalize("NFKC", text)):
        return "code"  # 'p50'·'p90' 같은 영문+숫자 약어는 민원인·구청 담당자가 못 읽는다
    if re.search(r"백분위|퍼센타일|분위수", text):
        return "jargon"  # '90백분위' 같은 통계 용어도 같은 이유로 거부(첫 회신은 중앙값만 말한다)
    bad = verify_numbers(text, table)
    if bad:
        return "numbers:" + ",".join(bad[:5])
    bad = verify_labels(text, table)
    return ("labels:" + ",".join(bad[:5])) if bad else None


# ---------------------------------------------------------------- 규칙 문장(템플릿)
def _fmt(v: float | int) -> str:
    return format(Decimal(repr(v)).normalize(), "f")


def template_text(table: dict[str, Any]) -> str:
    """표의 숫자를 그대로 끼운 2~3문장. AI를 쓰지 않는 모드와 신고 0건일 때 쓴다."""
    p = table["period"]
    span = f"{p['from']['month']}월 {p['from']['day']}일부터 {p['to']['month']}월 {p['to']['day']}일까지"
    if table["received"] == 0:
        return f"{span} 접수된 민원이 없습니다."
    pr = table["processed"]
    s1 = f"{span} 접수된 민원은 {table['received']}건이고, 이 가운데 {pr['num']}건({int_pct(pr['num'], pr['den'])}%)이 처리됐습니다."
    a = b = ""
    if table["top_categories"]:
        c = table["top_categories"][0]
        a = f"가장 많은 유형은 {c['category']} {c['count']}건"
    if table["peak_hours"]:
        h = table["peak_hours"][0]
        b = f"{h['label']}에 가장 많이({h['count']}건) 접수됐습니다."
    s2 = f"{a}이고, {b}" if a and b else (f"{a}입니다." if a else (f"민원은 {b}" if b else ""))
    rp = table["reply_within_24h"]
    fr = table["first_reply_min"]
    parts3: list[str] = []
    ratio = fmt_ratio(rp["num"], rp["den"])  # 분모 0이면 None → 뺀다
    if ratio is not None:
        parts3.append(f"24시간 안 회신은 {ratio}")
    dur = fmt_duration(fr["p50"])
    if dur is not None:
        parts3.append(f"첫 회신 중앙값은 {dur}")
    s3 = (", ".join(parts3) + "입니다.") if parts3 else ""
    return " ".join(s for s in (s1, s2, s3) if s)


# ---------------------------------------------------------------- 캐시(프로세스 메모리)
_cache: dict[str, tuple[float, Narrative]] = {}
_locks: dict[str, asyncio.Lock] = {}


def reset_cache() -> None:
    _cache.clear()
    _locks.clear()


def _get(key: str) -> Narrative | None:
    hit = _cache.get(key)
    if hit is None:
        return None
    if time.monotonic() >= hit[0]:
        _cache.pop(key, None)
        return None
    return hit[1]


def _put(key: str, val: Narrative, ttl: float) -> None:
    if len(_cache) >= CACHE_MAX:
        now = time.monotonic()
        for k in [k for k, (exp, _) in _cache.items() if exp <= now] or [min(_cache, key=lambda k: _cache[k][0])]:
            _cache.pop(k, None)
    _cache[key] = (time.monotonic() + ttl, val)


# ---------------------------------------------------------------- 호출 기록(ai_calls)
async def _record(env: str, model: str, ok: bool, code: str | None, tin: int = 0, tout: int = 0, cost: float = 0.0, ms: int | None = None) -> None:
    try:
        async with db.tx() as conn:
            await conn.execute(
                "insert into app.ai_calls (purpose, provider, model, env, report_id, tokens_in, tokens_out, cost_usd, latency_ms, ok, error_code, cache_hit) "
                "values ('narrative', 'openai', %s, %s, null, %s, %s, %s, %s, %s, %s, false)",
                (model, env, tin, tout, round(cost, 8), ms, ok, code),
            )
    except Exception:  # noqa: BLE001  (기록 실패가 응답을 막지 않는다)
        log.exception("narrative ai_calls insert failed")


HOURLY_AI_MAX = 20  # 최근 1시간에 문장을 만들려고 provider 를 부른 횟수 상한(날짜 키를 바꿔 가며 유료 호출을 끌어내는 것을 막는다)


async def _recent_ai_calls() -> int:
    """최근 1시간 안 리포트 문장용 provider 호출 수(캐시·예산/차단기 거절 행은 제외 — budget.COUNTED_CALLS_SQL)."""
    async with db.tx() as conn:
        cur = await conn.execute(
            "select count(*)::int as n from app.ai_calls where purpose = 'narrative' and created_at > now() - interval '1 hour' and " + budget.COUNTED_CALLS_SQL
        )
        row = await cur.fetchone()
    return int(row["n"]) if row else 0


async def _ask_luna(table: dict[str, Any], env: str) -> Narrative:
    model = openai.writer_model()
    if breaker.is_open("luna"):
        await _record(env, model, False, "breaker")
        return Narrative(None, False, "none", "breaker")
    t0 = time.perf_counter()
    try:
        async with asyncio.timeout(TIMEOUT_S):
            if not await budget.ok_low_priority(env, openai.EST_COST_NARRATIVE):  # 리포트 문장은 분류·초안보다 먼저 포기
                await _record(env, model, False, "budget")
                return Narrative(None, False, "none", "budget")
            res = await openai.narrate_period(table_json(table), TIMEOUT_S)
    except (AiCallError, TimeoutError) as e:
        code = e.code if isinstance(e, AiCallError) else "timeout"
        if code in breaker.COUNTED_CODES:  # provider 5xx·시간 초과만(L30)
            breaker.record_failure("luna")
        tin, tout, cost, _ms = openai.usage_of(e)  # 응답은 왔지만 검증에 걸린 유료 호출이면 비용을 남긴다(L10)
        if cost > 0:
            ledger.append(model, tin, tout, cost)
        await _record(env, model, False, code, tin, tout, cost, ms=int((time.perf_counter() - t0) * 1000))
        return Narrative(None, False, "none", code)
    breaker.record_success("luna")
    if res.cost_usd > 0:
        ledger.append(res.model, res.tokens_in, res.tokens_out, res.cost_usd)  # 돈이 나간 호출은 대조 결과와 관계없이 장부에 남긴다
    text = str(res.data["narrative"]).strip()
    why = check_text(text, table)
    await _record(env, res.model, why is None, None if why is None else "validator", res.tokens_in, res.tokens_out, res.cost_usd, res.latency_ms)
    if why is not None:
        log.warning("narrative rejected: %s", why.split(":")[0])  # 문장·숫자는 로그에 남기지 않는다
        return Narrative(None, False, "none", why)
    return Narrative(text, True, "ai")


def _from_template(table: dict[str, Any], reason: str | None = None) -> Narrative:
    text = template_text(table)
    why = check_text(text, table)  # 규칙 문장도 같은 대조를 통과해야 나간다
    if why is not None:
        log.error("narrative template failed own check: %s", why)
        return Narrative(None, False, "none", "template_" + why)
    return Narrative(text, True, "template", reason)


def _reuse_or_template(old_text: str | None, table: dict[str, Any], reason: str) -> Narrative:
    """예전 AI 문장이 지금 표로도 대조를 통과하면 그대로(숫자가 모두 지금 표 안의 값), 아니면 규칙 문장."""
    if old_text and check_text(old_text, table) is None:
        return Narrative(old_text, True, "ai", reason)
    return _from_template(table, reason)


# ---------------------------------------------------------------- DB 캐시(app.ai_cache, 인스턴스끼리 나눠 쓴다)
def period_key(model: str, frm: date, to: date, scope: str = SCOPE) -> bytes:
    """같은 기간·같은 범위는 한 줄. 숫자 표의 해시는 result.table_hash에 따로 둔다."""
    return hashlib.sha256(f"narrative|{model}|{PROMPT_VERSION}|{scope}|{frm.isoformat()}|{to.isoformat()}".encode()).digest()


async def _store_get(key: bytes) -> tuple[dict[str, Any], float] | None:
    """(result, 마지막 생성·맡기 뒤 지난 초). result = {"text": str|None, "table_hash": str|None}."""
    async with db.tx() as conn:
        cur = await conn.execute(
            "select result, extract(epoch from (now() - created_at))::float8 as age from app.ai_cache where key = %s", (key,)
        )
        row = await cur.fetchone()
    return None if row is None else (dict(row["result"]), float(row["age"]))


async def _store_claim(key: bytes, model: str, min_age_s: float) -> bool:
    """이 기간 문장을 지금 만들 권리를 얻는다. 줄이 없거나 min_age_s보다 오래됐을 때만 created_at=now()로 바꾸고 True.
    다른 인스턴스가 방금 맡았으면 False(AI를 부르지 않는다). 예전 문장(result)은 그대로 둔다."""
    async with db.tx() as conn:
        cur = await conn.execute(
            "insert into app.ai_cache (key, purpose, model, prompt_version, result) values (%s, 'narrative', %s, %s, %s) "
            "on conflict (key) do update set created_at = now() "
            "where app.ai_cache.created_at <= now() - make_interval(secs => %s) returning 1",
            (key, model, PROMPT_VERSION, Jsonb({"text": None, "table_hash": None}), float(min_age_s)),
        )
        return await cur.fetchone() is not None


async def _store_put(key: bytes, table_hash_: str, text: str) -> None:
    async with db.tx() as conn:
        await conn.execute("update app.ai_cache set result = %s where key = %s", (Jsonb({"text": text, "table_hash": table_hash_}), key))


async def make(m: dict[str, Any], frm: date, to: date, *, force: bool = False, allow_ai: bool = True) -> Narrative:
    """compute_summary 결과(m)와 기간(KST 날짜)으로 문장을 만든다. 예외를 밖으로 내지 않는다.
    force=True는 직원 '다시 만들기'(15분 규칙 대신 60초 규칙)."""
    table: dict[str, Any] | None = None
    try:
        table = build_table(m, frm, to)
        mode = await ai_mode.get_mode()
        if mode != "live" or table["received"] == 0:
            return _from_template(table)
        env = ai_mode.get_env()
        model = openai.writer_model()
        h = table_hash(table, model)
        if not allow_ai:  # 둘러보기: 이미 만든 문장(메모리 캐시)만 보여 주고, AI 호출·DB 캐시 쓰기는 하지 않는다
            return _get(h) or _from_template(table, "guest")
        if not force:
            hit = _get(h)
            if hit is not None:
                return hit
        pkey = period_key(model, frm, to)
        lock = _locks.setdefault(pkey.hex(), asyncio.Lock())
        async with lock:  # 같은 인스턴스 안의 동시 요청은 한 번만 DB·AI를 본다
            return await _make_live(table, h, pkey, model, env, force)
    except Exception:  # noqa: BLE001
        log.exception("narrative failed")
        if table is not None:
            try:
                return _from_template(table, "internal")
            except Exception:  # noqa: BLE001
                pass
        return Narrative(None, False, "none", "internal")


async def _make_live(table: dict[str, Any], h: str, pkey: bytes, model: str, env: str, force: bool) -> Narrative:
    if not force:
        hit = _get(h)  # 기다리는 동안 다른 요청이 채웠을 수 있다
        if hit is not None:
            return hit
    min_age = FORCE_MIN_AGE_S if force else REGEN_MIN_AGE_S
    try:
        row = await _store_get(pkey)
    except Exception:  # noqa: BLE001  (캐시를 못 보면 돈이 새지 않게 AI를 부르지 않는다)
        log.exception("narrative cache read failed")
        return _from_template(table, "cache_error")
    old_text: str | None = None
    if row is not None:
        res, age = row
        old_text = res.get("text") or None
        if old_text and res.get("table_hash") == h and not force:
            out = Narrative(old_text, True, "ai")
            _put(h, out, CACHE_TTL_S)
            return out
        if age < min_age:  # 15분 안: 숫자가 바뀌었어도 다시 부르지 않는다
            return _reuse_or_template(old_text, table, "fresh")
    try:
        if await _recent_ai_calls() >= HOURLY_AI_MAX:  # 새 호출이 필요한 시점에만 센다(캐시 적중은 영향 없음)
            return _reuse_or_template(old_text, table, "rate_limited")
    except Exception:  # noqa: BLE001  (세지 못하면 돈이 새지 않게 AI를 부르지 않는다)
        log.exception("narrative rate check failed")
        return _from_template(table, "cache_error")
    try:
        claimed = await _store_claim(pkey, model, min_age)
    except Exception:  # noqa: BLE001
        log.exception("narrative cache claim failed")
        return _from_template(table, "cache_error")
    if not claimed:  # 다른 인스턴스가 방금 맡았다
        return _reuse_or_template(old_text, table, "claimed_elsewhere")
    out = await _ask_luna(table, env)
    if out.text is None:  # 상한·차단기·시간 초과·대조 실패 → 규칙 문장(다음 시도는 15분 뒤)
        return _reuse_or_template(old_text, table, out.reason or "ai_failed")
    try:
        await _store_put(pkey, h, out.text)
    except Exception:  # noqa: BLE001
        log.exception("narrative cache write failed")
    _put(h, out, CACHE_TTL_S)
    return out
