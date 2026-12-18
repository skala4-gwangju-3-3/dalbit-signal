"""합성 과거 신고(최근 15일, 고정 씨앗). 성수·건대 120건 + 사당·가로수길·창동 75건 + 달빛야장 1기 6곳 127건(스위치 켜짐일 때만).
상권마다 20~30건 안팎, 상태는 '처리할 것'(방금 들어온 미처리·열람 후 조치 중) 몇 건 + 회신 완료 다수 + 24시간 넘어 지자체로 넘긴 몇 건.
실제 통계처럼 꾸미지 않는다: 화면에는 '가상 신고 N건(합성데이터)'로 표시된다(N은 total_count())."""
from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.http import CROCKFORD

SEED = 20261216
COUNT = 120  # 기존 5곳(성수·건대). 이 값과 build_rows()는 바꾸지 않는다(시험이 해시로 고정).
# 달빛야장 1기 6곳: (상권 id, 구역·번호 접두어, 건수). 구역 id는 '{접두어}-1'(0094b: 상권마다 구역 1개). 접수번호는 '{접두어}1-XXXX'.
YJ_AREAS: tuple[tuple[str, str, int], ...] = (
    ("yj-kondae-mat", "KM", 22), ("yj-sadang-orak", "SO", 21), ("yj-sadang1", "SM", 20),
    ("yj-serosu", "SR", 22), ("yj-changdong-st", "CS", 21), ("yj-sangbong", "SB", 21),
)  # fmt: skip
YJ_COUNT = sum(n for _, _, n in YJ_AREAS)
YJ_CODE_PREFIXES = tuple(f"{p}1-" for _, p, _ in YJ_AREAS)
YJ_COUNT_V1 = (9, 8, 7, 8, 8, 7)  # 처음 넣었던 47건(상권별). 운영에 이미 있는 행 수 — 추가 SQL이 이만큼은 빼고 넣는다.
# 기존 상권 나머지 3곳: (상권 id, 구역 접두어(app.areas.code_prefix), 건수). 구역은 {접두어}-1~4(0092).
EXTRA_AREAS: tuple[tuple[str, str, int], ...] = (("sadang", "SD", 26), ("garosu", "GR", 25), ("changdong", "CD", 24))
EXTRA_COUNT = sum(n for _, _, n in EXTRA_AREAS)
EXTRA_IDS = tuple(a for a, _, _ in EXTRA_AREAS)
EXTRA_CODE_PREFIXES = tuple(f"{p}{no}-" for _, p, _ in EXTRA_AREAS for no in range(1, 5))


def total_count(yajang_on: bool) -> int:
    """화면 문구용 가상 신고 총수. 1기 스위치가 꺼져 있으면 1기 6곳을 뺀 수."""
    return COUNT + EXTRA_COUNT + (YJ_COUNT if yajang_on else 0)


ZONES = [("SS", i) for i in range(1, 5)] + [("KD", i) for i in range(1, 5)]
CATS = [("noise", 30), ("trash", 25), ("passage", 15), ("smoking", 10), ("outdoor_area", 8), ("safety", 5), ("other", 7)]
TEXTS = {
    "noise": ["가게 앞에서 음악 소리가 너무 커요", "새벽까지 고성방가가 이어져요", "오토바이 공회전 소리가 계속돼요"],
    "trash": ["골목에 쓰레기가 쌓여 있어요", "음식물 쓰레기통이 넘쳐서 냄새가 나요", "빈 병이 길가에 널려 있어요"],
    "passage": ["입간판이 보행로를 막고 있어요", "가게 앞 대기 줄이 통로를 막아요", "킥보드가 출입구 앞에 쌓여 있어요"],
    "smoking": ["금연구역에서 담배를 피워요", "가게 앞 흡연 냄새가 심해요", "꽁초가 계속 버려져요"],
    "outdoor_area": ["야외 테이블이 도로까지 나와 있어요", "밤늦게까지 야외 영업을 해요", "파라솔이 보도를 차지해요"],
    "safety": ["취객끼리 다투고 있어요", "가로등이 꺼져 있어 어두워요", "쓰러진 사람이 있어요"],
    "other": ["영업시간을 알고 싶어요", "골목이 예뻐서 좋아요", "벽에 낙서가 있어요"],
}
HOUR_W = {18: 6, 19: 9, 20: 12, 21: 14, 22: 16, 23: 14, 0: 10, 1: 8, 2: 5, 12: 2, 15: 2, 16: 2}


def _row(rng: random.Random, now: datetime, prefix: str, no: int, i: int, used: set[str]) -> dict[str, Any]:
    """구역이 정해진 뒤의 난수 소비 순서가 곧 규칙이다(기존 120건이 그대로 나오도록 순서를 바꾸지 않는다)."""
    cats, wts = zip(*CATS, strict=True)
    hours, hw = zip(*HOUR_W.items(), strict=True)
    kst = timedelta(hours=9)
    day = rng.randint(1, 14)
    h = rng.choices(hours, weights=hw)[0]
    base_kst = (now + kst).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=day)
    created = base_kst + timedelta(hours=h, minutes=rng.randint(0, 59)) - kst
    if created > now - timedelta(hours=1):
        created -= timedelta(days=1)
    cat = rng.choices(cats, weights=wts)[0]
    urg = ("urgent" if rng.random() < 0.6 else "normal") if cat == "safety" else ("low" if rng.random() < 0.12 else "normal")
    while True:
        code = f"{prefix}{no}-" + "".join(rng.choice(CROCKFORD) for _ in range(4))
        if code not in used:
            used.add(code)
            break
    r = rng.random()
    ack_min = rng.randint(3, 40)
    act_min = ack_min + rng.randint(10, 120)
    status = "replied" if r < 0.82 else "escalated"
    reply_min = None if status == "escalated" else act_min + rng.randint(5, 700 if rng.random() > 0.08 else 1500)
    return {
        "code": code, "zone": f"{prefix}-{no}", "created": created, "cat": cat, "urg": urg, "txt": rng.choice(TEXTS[cat]),
        "conf": round(rng.uniform(0.78, 0.99), 3), "status": status, "ack_min": ack_min, "act_min": act_min, "reply_min": reply_min,
        "resolve_code": rng.choice(["warned", "cleaned", "cleaned", "not_applicable"]), "idx": i,
    }


def build_rows(now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    rng = random.Random(SEED)
    used: set[str] = set()
    rows: list[dict[str, Any]] = []
    for i in range(COUNT):
        prefix, no = ZONES[rng.choices(range(8), weights=[14, 14, 10, 9, 14, 12, 9, 8])[0]]
        rows.append(_row(rng, now, prefix, no, i, used))
    return rows


CUTOFF_H = 30  # 처리가 끝난 행은 이만큼 이전에 접수된 것으로(회신·이관 시각이 미래로 나가지 않게)


def _shape(rng: random.Random, now: datetime, r: dict[str, Any], kind: str) -> None:
    """_row가 만든 행의 상태·시각을 kind(pending·escalated·replied)에 맞게 고친다. 기존 120건에는 쓰지 않는다."""
    if kind == "pending":
        mins = rng.randint(12, 190)
        r["created"] = now - timedelta(minutes=mins)
        if mins > 60 and rng.random() < 0.5:  # 열람은 했고 조치 중
            r.update(status="acked", ack_min=rng.randint(3, 20), act_min=None, reply_min=None, resolve_code=None)
        else:
            r.update(status="assigned", ack_min=None, act_min=None, reply_min=None, resolve_code=None)
        return
    cutoff, floor = now - timedelta(hours=CUTOFF_H), now - timedelta(days=14, hours=12)
    while r["created"] > cutoff:
        r["created"] -= timedelta(days=1)
    while r["created"] < floor:
        r["created"] += timedelta(days=1)
    if kind == "escalated":
        r.update(status="escalated", reply_min=None)
    else:
        r["status"] = "replied"
        if r["reply_min"] is None:
            r["reply_min"] = r["act_min"] + rng.randint(5, 700)


def _area_rows(rng: random.Random, now: datetime, used: set[str], prefix: str, n: int, ai: int, zone_no, start: int) -> list[dict[str, Any]]:  # noqa: ANN001
    """한 상권 n건. 앞쪽부터 처리할 것 2~3건, 이관 2~3건, 나머지는 회신 완료(앞쪽에 둬서 일부만 잘라 써도 분포가 유지된다)."""
    n_pend, n_esc = 2 + ai % 2, 2 + (ai + 1) % 2
    out: list[dict[str, Any]] = []
    for j in range(n):
        r = _row(rng, now, prefix, zone_no(rng), start + j, used)
        _shape(rng, now, r, "pending" if j < n_pend else "escalated" if j < n_pend + n_esc else "replied")
        out.append(r)
    return out


def build_yajang_rows(now: datetime | None = None, generation: int = 0, taken: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """달빛야장 1기 6곳 가상 신고. 기존 120건과 따로 만든 난수(씨앗 'yj-{generation}')를 쓴다.
    generation: 이미 보관 처리된 1기 가상 신고 세대 수(다시 넣을 때마다 올라가 접수번호가 겹치지 않게). taken: DB에 이미 있는 접수번호."""
    now = now or datetime.now(UTC)
    rng = random.Random(f"yj-{generation}")
    used: set[str] = set(taken)
    rows: list[dict[str, Any]] = []
    for ai, (_area, prefix, n) in enumerate(YJ_AREAS):
        rows += _area_rows(rng, now, used, prefix, n, ai, lambda _r: 1, COUNT + EXTRA_COUNT + len(rows))
    return rows


def build_extra_rows(now: datetime | None = None, generation: int = 0, taken: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """사당역·가로수길·창동 가상 신고(구역 4개씩에 나눠). 씨앗 'ex-{generation}'. 기존 120건과 따로 만든 난수."""
    now = now or datetime.now(UTC)
    rng = random.Random(f"ex-{generation}")
    used: set[str] = set(taken)
    rows: list[dict[str, Any]] = []
    for ai, (_area, prefix, n) in enumerate(EXTRA_AREAS):
        rows += _area_rows(rng, now, used, prefix, n, ai, lambda r: r.choices((1, 2, 3, 4), weights=(4, 3, 3, 2))[0], COUNT + len(rows))
    return rows


INSERT_SQL = """
insert into app.reports (public_code, zone_id, area_id, lang, text_masked, summary_ko, category, urgency, rule_category, rule_urgency,
  ai_source, ai_model, ai_confidence, ai_attempted_at, status, store_ids, created_at, updated_at, ack_due_at, action_due_at, reply_due_at,
  acked_at, resolved_at, replied_at, escalated_at, resolve_code, is_synthetic)
select %(code)s, z.id, z.area_id, 'ko', %(txt)s, %(txt)s, %(cat)s::app.category, %(urg)s::app.urgency, %(cat)s::app.category, %(urg)s::app.urgency,
  'ai', 'jev-1.14.0', %(conf)s, %(created)s, %(status)s::app.report_status,
  coalesce((select array_agg(s.id) from app.stores s where s.zone_id = z.id), '{}'::uuid[]),
  %(created)s, coalesce(%(replied)s, %(escalated)s, %(resolved)s, %(acked)s, %(created)s), d.ack_due, d.action_due, d.reply_due,
  %(acked)s, %(resolved)s, %(replied)s, %(escalated)s, %(resolve_code)s::app.resolve_code, true
  from app.zones z cross join lateral app.due_times(%(created)s, %(urg)s::app.urgency) d
 where z.id = %(zone)s
on conflict (public_code) do nothing
"""


def insert_params(r: dict[str, Any]) -> dict[str, Any]:
    c = r["created"]
    def at(k: str) -> datetime | None:
        return c + timedelta(minutes=r[k]) if r[k] is not None else None

    replied = at("reply_min")
    return {
        **r,
        "acked": at("ack_min"),
        "resolved": at("act_min"),
        "replied": replied,
        "escalated": c + timedelta(hours=24) if r["status"] == "escalated" else None,
    }
