"""시연 도구: 초기화·시간 이동·팀 기기 등록(ops + settings.demo.enabled, 아니면 404). 셀프 체험은 스위치가 꺼져 있으면 404."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta, timezone
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Header, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core import appsettings, db
from app.core.areas import YAJANG_IDS, yajang_on
from app.core.auth import Principal, require_roles
from app.core.errors import ApiError
from app.core.http import (
    CROCKFORD,
    PRIVATE_NO_STORE,
    TEAM_COOKIE,
    TEAM_MAX_AGE,
    device_cookie,
    device_hash,
    iso,
    json_response,
    sign_team_cookie,
)
from app.core.ratelimit import enforce_db
from app.domain.ai.intake import mask_pii_regex, normalize, rule_classify
from app.domain.ai.templates import default_reply, validate_reply
from app.domain.demo import synthetic
from app.domain.push import service as push
from app.routers.public_reports import STATUS_SQL, build_public_status
from app.routers.staff_reports import load_detail

router = APIRouter()
RidPath = Annotated[UUID, Path(alias="id")]

DEMO_CASES = [
    ("noise", "urgent", "가게 앞에서 30분째 고성이 이어진다는 민원", "가게 앞에서 30분째 고성이 이어져요"),
    ("trash", "normal", "골목에 쓰레기가 쌓여 냄새가 난다는 민원", "골목에 쓰레기가 쌓여서 냄새가 심해요"),
]


class AgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes: Literal[0, 1200, 1441]


class DeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=30)


async def require_demo_on() -> None:
    d = await appsettings.get("demo", {}) or {}
    if not d.get("enabled"):
        raise ApiError(404, "NOT_FOUND")


def _ops(): # noqa: ANN202
    return require_roles("ops", hide_as_404=True)


DEMO_ROSTER_AREAS = ["seongsu-cafe", "kondae"]
KST = timezone(timedelta(hours=9))
SHIFT_H = 4  # 근무 칸 길이: 02·06·10·14·18·22시에 시작하는 4시간 칸(seed_accounts.py 의 18·22·02 칸과 같은 눈금)
MIN_PIECE = timedelta(minutes=15)


def roster_window(now: datetime) -> tuple[datetime, datetime, int]:
    """초기화가 만드는 구간 [w0, w1)과 '지금'이 든 칸의 번호. 모두 정시(02·06·10·14·18·22시) 눈금 위.
    오늘 밤 18:00부터 시작해 다음 날 06:00까지(자정~06시에는 어제 18:00부터), 낮에는 지금 칸부터 이어서 빈틈이 없고 지금보다 8시간 이상 앞까지 덮는다."""
    k = now.astimezone(KST)
    night = k.replace(hour=18, minute=0, second=0, microsecond=0)
    if k.hour < 6:
        night -= timedelta(days=1)
    anchor = k.replace(hour=2, minute=0, second=0, microsecond=0)
    if k < anchor:
        anchor -= timedelta(days=1)
    cur = anchor + timedelta(hours=SHIFT_H * int((k - anchor) // timedelta(hours=SHIFT_H)))
    w0 = min(night, cur)
    w1 = max(night, cur) + timedelta(hours=12)
    return w0.astimezone(UTC), w1.astimezone(UTC), int((cur - w0) // timedelta(hours=SHIFT_H))


def roster_plan(now: datetime, pools: dict[str, list[str]]) -> dict[str, list[tuple[datetime, datetime, str, str | None]]]:
    """상권별 근무 칸. 지금 칸은 성수=주 당번(pool[0]), 건대=그다음 사람이고, 칸마다 한 사람씩 돌려 두 상권이 같은 시각에 같은 사람이 되지 않게 한다.
    예비는 다음 칸 사람. 사람이 한 명뿐이면 어쩔 수 없이 같은 사람."""
    w0, w1, c = roster_window(now)
    n_slots = int((w1 - w0) // timedelta(hours=SHIFT_H))
    out: dict[str, list[tuple[datetime, datetime, str, str | None]]] = {}
    for ai, area in enumerate(DEMO_ROSTER_AREAS):
        pool = pools.get(area) or []
        if not pool:
            continue
        n = len(pool)
        rows = []
        for i in range(n_slots):
            who = pool[(i - c + ai) % n]
            bk = pool[(i + 1 - c + ai) % n] if n > 1 else None
            rows.append((w0 + timedelta(hours=SHIFT_H * i), w0 + timedelta(hours=SHIFT_H * (i + 1)), who, bk))
        out[area] = rows
    return out


def _free_pieces(a: datetime, b: datetime, busy: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """[a,b) 에서 busy(사람이 직접 쓴 칸)와 겹치는 부분을 뺀 조각. 15분 미만 조각은 버린다."""
    pieces = [(a, b)]
    for bs, be in sorted(busy):
        nxt = []
        for x, y in pieces:
            if be <= x or bs >= y:
                nxt.append((x, y))
                continue
            if bs > x:
                nxt.append((x, bs))
            if be < y:
                nxt.append((be, y))
        pieces = nxt
    return [(x, y) for x, y in pieces if y - x >= MIN_PIECE]


# 사람이 쓴 칸 = 같은 상권·같은 created_at 의 roster_changes 'put' 이 있는 칸. 초기화·seed·옛 칸은 지워도 된다.
HUMAN_ROW = "exists (select 1 from app.roster_changes rc where rc.reason = 'put' and rc.area_id = d.area_id and rc.created_at = d.created_at)"


async def rebuild_demo_roster(conn: Any, actor: UUID | None, now: datetime | None = None) -> int:
    """성수·건대의 당번표를 정시(4시간) 칸으로 다시 만든다. 오늘 밤 18:00부터 빈틈·겹침 없이, 상권마다 다른 사람.
    무대 휴대폰 당번(settings.demo_duty.primary)이 지금 성수 당번, backup 이 지금 건대 당번이다. 계정이 없으면 건드리지 않는다.
    지우는 것은 초기화·seed·옛 칸뿐이다: 당번이 직접 쓴 칸(roster_changes 'put')은 그대로 두고 그 시간은 비워 둔다."""
    dd = await appsettings.get("demo_duty", {}) or {}
    primary, backup = dd.get("primary"), dd.get("backup")
    if not primary:
        return 0
    cur = await conn.execute("select user_id from app.profiles where user_id = any(%s::uuid[]) and role = 'duty' and active", ([primary, backup or primary],))
    ok = {str(r["user_id"]) for r in await cur.fetchall()}
    if primary not in ok:
        return 0
    backup = backup if backup in ok and backup != primary else None
    a = DEMO_ROSTER_AREAS
    now = (now or datetime.now(UTC)).replace(second=0, microsecond=0)
    pools: dict[str, list[str]] = {}
    for area in a:
        cur = await conn.execute(
            "select user_id from app.profiles where role = 'duty' and active and %s = any(area_ids) order by display_name, user_id", (area,)
        )
        others = [str(r["user_id"]) for r in await cur.fetchall() if str(r["user_id"]) not in (primary, backup)]
        pools[area] = [primary, *([backup] if backup else []), *others]
    plan = roster_plan(now, pools)
    w0, w1, _ = roster_window(now)
    cur = await conn.execute(
        f"select d.area_id, d.starts_at, d.ends_at from app.duty_roster d where d.area_id = any(%s) and d.starts_at < %s and d.ends_at > %s and {HUMAN_ROW}", (a, w1, w0)
    )
    human: dict[str, list[tuple[datetime, datetime]]] = {x: [] for x in a}
    for r in await cur.fetchall():
        human[r["area_id"]].append((r["starts_at"], r["ends_at"]))
    cur = await conn.execute("select count(*)::int as n from app.duty_roster where area_id = any(%s) and starts_at < %s and ends_at > %s", (a, w1, w0))
    before = (await cur.fetchone() or {"n": 0})["n"]
    # 구간 안의 초기화·seed·옛 칸을 지운다(구간 밖으로 삐져나온 꼬리는 15분 이상이면 되살린다). 사람이 쓴 칸은 지우지 않는다.
    cur = await conn.execute(
        f"select d.area_id, d.starts_at, d.ends_at, d.user_id, d.backup_user_id, d.created_at from app.duty_roster d where d.area_id = any(%s) and d.starts_at < %s and d.ends_at > %s and not {HUMAN_ROW}",
        (a, w1, w0),
    )
    stale = await cur.fetchall()
    await conn.execute(
        f"delete from app.duty_roster d where d.area_id = any(%s) and d.starts_at < %s and d.ends_at > %s and not {HUMAN_ROW}", (a, w1, w0)
    )
    # 예전 초기화가 남긴 15분 미만 토막(구간 밖)도 정리한다. 사람이 쓴 칸은 길이와 상관없이 둔다.
    await conn.execute(f"delete from app.duty_roster d where d.area_id = any(%s) and d.ends_at - d.starts_at < interval '15 minutes' and not {HUMAN_ROW}", (a,))
    async with conn.cursor() as c2:
        tails = []
        for r in stale:
            for x, y in ((r["starts_at"], min(r["ends_at"], w0)), (max(r["starts_at"], w1), r["ends_at"])):
                if y - x >= MIN_PIECE:
                    tails.append((r["area_id"], x, y, r["user_id"], r["backup_user_id"], r["created_at"]))
        if tails:
            await c2.executemany("insert into app.duty_roster (area_id, starts_at, ends_at, user_id, backup_user_id, created_at) values (%s, %s, %s, %s, %s, %s)", tails)
        ins = [(area, x, y, who, bk) for area, rows in plan.items() for s, e, who, bk in rows for x, y in _free_pieces(s, e, human[area])]
        await c2.executemany("insert into app.duty_roster (area_id, starts_at, ends_at, user_id, backup_user_id) values (%s, %s, %s, %s, %s)", ins)
        await c2.executemany(
            "insert into app.roster_changes (area_id, from_at, to_at, actor_id, reason, before_n, after_n) values (%s, %s, %s, %s, 'demo_reset', %s, %s)",
            [(x, w0, w1, actor, before if i == 0 else 0, sum(1 for t in ins if t[0] == x)) for i, x in enumerate(plan)],
        )
    return len(plan)

# 시연 신고(처리 중)의 기한 기준 시각을 접수 시각보다 뒤로 미루는 분. 긴급(소음) 1건은 약 1시간, 보통(쓰레기) 건은 4시간 뒤가 열람 기한.
DEMO_DUE_SHIFT_MIN = (50, 240)
AWAITING_REPLY_CASE = ("passage", "normal", "가게 앞 입간판이 보행로를 막고 있다는 민원", "가게 앞 입간판이 보행로를 막고 있어요", "warned")


async def _new_demo_code(conn: Any) -> str:
    """시연 신고 번호: 'SS2-D' + 무작위 3자. 보관된 예전 시연 건과 겹치면 다시 뽑는다(예전 방식은 시각 기반 704가지라
    초기화를 여러 번 하면 reports_public_code_key 충돌로 500이 났다. 운영 종단 시험에서 재현)."""
    for _ in range(20):
        code = "SS2-D" + "".join(secrets.choice(CROCKFORD) for _ in range(3))
        cur = await conn.execute("select 1 from app.reports where public_code = %s", (code,))
        if await cur.fetchone() is None:
            return code
    raise ApiError(500, "INTERNAL", "시연 민원 번호를 만들지 못했어요. 다시 눌러 주세요.")


async def _insert_awaiting_reply_case(conn: Any) -> str:
    """성수카페거리 2구역의 '회신 대기' 시연 신고 1건: 조치까지 끝났고 AI 초안이 채워져 있으며 아직 회신 전.
    둘러보기(당번)에서 초안을 읽기 전용으로 볼 수 있다. 접수는 초기화 50분 전이라 회신 기한(24시간)은 한참 남는다."""
    cat, urg, summary, text, action = AWAITING_REPLY_CASE
    code = await _new_demo_code(conn)
    draft, _ = default_reply(cat, "final", "ko", action)
    cur = await conn.execute(
        "with z as (select id, area_id from app.zones where id = 'SS-2'), "
        "st as (select coalesce(array_agg(id), '{}'::uuid[]) as ids from app.stores where zone_id = 'SS-2' and active), "
        "c as (select now() - interval '50 minutes' as t), "
        "dt as (select d.* from c, app.due_times(c.t, %(urg)s::app.urgency) d), "
        "ins as (insert into app.reports (public_code, zone_id, area_id, lang, text_masked, summary_ko, category, urgency, rule_category, rule_urgency, ai_source, ai_attempted_at, "
        " status, store_ids, created_at, ack_due_at, action_due_at, reply_due_at, acked_at, resolved_at, resolve_code, is_demo_case) "
        " select %(code)s, z.id, z.area_id, 'ko', %(text)s, %(summary)s, %(cat)s::app.category, %(urg)s::app.urgency, %(cat)s::app.category, %(urg)s::app.urgency, 'rule', c.t, "
        " 'resolved', st.ids, c.t, dt.ack_due, dt.action_due, dt.reply_due, c.t + interval '6 minutes', c.t + interval '27 minutes', %(action)s::app.resolve_code, true "
        " from z, st, c, dt returning id, store_ids, created_at, resolve_code), "
        "rp as (insert into app.replies (report_id, lang, draft_text, draft_source, draft_created_at) select id, 'ko', %(draft)s, 'template', created_at + interval '30 minutes' from ins returning 1), "
        "ev as (insert into app.report_events (report_id, type, actor_role, detail, created_at) "
        " select id, 'received', 'system', '{}'::jsonb, created_at from ins "
        " union all select id, 'assigned', 'system', jsonb_build_object('stores', cardinality(store_ids)), created_at + interval '1 second' from ins "
        " union all select id, 'acked', 'merchant', '{}'::jsonb, created_at + interval '6 minutes' from ins "
        " union all select id, 'resolved', 'merchant', jsonb_build_object('code', resolve_code::text), created_at + interval '27 minutes' from ins "
        " union all select id, 'draft_created', 'duty', '{}'::jsonb, created_at + interval '30 minutes' from ins returning 1) "
        "select id from ins",
        {"urg": urg, "code": code, "text": text, "summary": summary, "cat": cat, "action": action, "draft": draft},
    )
    return str((await cur.fetchone())["id"])  # type: ignore[index]


# 가상 신고마다 처리 기록(접수→배정→열람→조치→초안→회신 또는 자동 인계)을 만든다. 기록이 없는 가상 신고에만(여러 번 눌러도 그대로).
SYNTH_EVENTS_SQL = """
insert into app.report_events (report_id, type, actor_role, detail, created_at)
select r.id, x.type, x.role, x.detail, x.at
  from app.reports r
  cross join lateral (values
    (1, 'received',      'system',   '{}'::jsonb, r.created_at),
    (2, 'assigned',      'system',   jsonb_build_object('stores', cardinality(r.store_ids)), r.created_at + interval '1 second'),
    (3, 'acked',         'merchant', '{}'::jsonb, r.acked_at),
    (4, 'resolved',      'merchant', jsonb_build_object('code', r.resolve_code::text), r.resolved_at),
    (5, 'draft_created', 'duty',     '{}'::jsonb, r.replied_at - interval '2 minutes'),
    (6, 'replied',       'duty',     jsonb_build_object('kind', 'final'), r.replied_at),
    (7, 'auto_escalated', 'system',  jsonb_build_object('demo_shift_min', 0), r.escalated_at)
  ) as x(ord, type, role, detail, at)
 where r.is_synthetic and r.archived_at is null and x.at is not null
   and not exists (select 1 from app.report_events e where e.report_id = r.id)
 order by r.created_at, r.id, x.ord
"""


async def _seed_synthetic_events(conn: Any) -> int:
    cur = await conn.execute(SYNTH_EVENTS_SQL)
    return int(cur.rowcount)


RESET_RL_PREFIXES = ("ip:", "dev:", "devday:", "sbx:", "newdev:", "newdevc:")  # 접수·체험 한도 키(newdev: 쿠키 없는 접수, newdevc: 새 기기 쿠키 발급). 'login:'(로그인 잠금) 등은 지우지 않는다


@router.post("/api/v1/demo/reset")
async def demo_reset(request: Request, p: Principal = _ops()):
    await require_demo_on()
    t0 = time.perf_counter()
    rows = synthetic.build_rows()
    async with db.tx() as conn:
        # 보관 대상은 시연이 만든 신고뿐이다(QB-06/S-05): 시연 모드가 켜진 동안 들어온 신고(demo_submit, 0104 트리거가 접수 시점에 표시)·시연 신고·시험 신고·체험 신고.
        # 시연이 꺼져 있던 때 들어온 실제 민원은 보관하지 않는다.
        cur = await conn.execute(
            "update app.reports set archived_at = now() where archived_at is null and not is_synthetic and (demo_submit or is_demo_case or is_test or is_sandbox)"
        )
        archived = cur.rowcount
        await conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where archived_at is not null)")
        # 속도 제한 기록은 접수 한도(ip·dev·devday·sbx·newdev·newdevc)만 지운다. 로그인 잠금(login:)·메일 한도·그 밖의 키는 남긴다.
        cur = await conn.execute("delete from app.rate_limits where " + " or ".join(["key like %s"] * len(RESET_RL_PREFIXES)), [p + "%" for p in RESET_RL_PREFIXES])
        cleared = cur.rowcount
        # 성수·건대 120건(1기 yj-*와 사당·가로수길·창동 제외)
        not_base = list(YAJANG_IDS) + list(synthetic.EXTRA_IDS)
        cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and archived_at is null and area_id <> all(%s)", (not_base,))
        have = (await cur.fetchone() or {"n": 0})["n"]
        if have < synthetic.COUNT:
            cur = await conn.execute("update app.reports set archived_at = now() where is_synthetic and archived_at is null and area_id <> all(%s)", (not_base,))
            async with conn.cursor() as c2:
                await c2.executemany(synthetic.INSERT_SQL, [synthetic.insert_params(r) for r in rows])
        # 사당역·가로수길·창동 75건: 모자라면 보관 후 새 세대로 다시 넣는다(1기와 같은 방식, 접수번호 겹침 방지).
        cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and archived_at is null and area_id = any(%s)", (list(synthetic.EXTRA_IDS),))
        ex_have = (await cur.fetchone() or {"n": 0})["n"]
        if ex_have < synthetic.EXTRA_COUNT:
            cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and area_id = any(%s)", (list(synthetic.EXTRA_IDS),))
            ex_gen = (await cur.fetchone() or {"n": 0})["n"]
            cur = await conn.execute("select public_code from app.reports where public_code like any(%s)", ([p + "%" for p in synthetic.EXTRA_CODE_PREFIXES],))
            ex_taken = {r["public_code"] for r in await cur.fetchall()}
            await conn.execute("update app.reports set archived_at = now() where is_synthetic and archived_at is null and area_id = any(%s)", (list(synthetic.EXTRA_IDS),))
            async with conn.cursor() as c2:
                await c2.executemany(synthetic.INSERT_SQL, [synthetic.insert_params(r) for r in synthetic.build_extra_rows(generation=ex_gen, taken=ex_taken)])
        # 달빛야장 1기 6곳: 기능 스위치가 켜져 있을 때만. 꺼져 있으면 남아 있는 1기 가상 신고도 보관 처리(꺼짐 = 기존 5곳 그대로).
        if await yajang_on():
            cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and archived_at is null and area_id = any(%s)", (list(YAJANG_IDS),))
            yj_have = (await cur.fetchone() or {"n": 0})["n"]
            if yj_have < synthetic.YJ_COUNT:
                # 보관된 행도 접수번호를 그대로 갖고 있으니, 세대 수를 씨앗에 섞고 이미 쓴 번호는 피해서 만든다(reports_public_code_key 충돌 방지).
                cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and area_id = any(%s)", (list(YAJANG_IDS),))
                gen = (await cur.fetchone() or {"n": 0})["n"]
                cur = await conn.execute("select public_code from app.reports where public_code like any(%s)", ([p + "%" for p in synthetic.YJ_CODE_PREFIXES],))
                taken = {r["public_code"] for r in await cur.fetchall()}
                await conn.execute("update app.reports set archived_at = now() where is_synthetic and archived_at is null and area_id = any(%s)", (list(YAJANG_IDS),))
                yj_rows = synthetic.build_yajang_rows(generation=gen, taken=taken)
                async with conn.cursor() as c2:
                    await c2.executemany(synthetic.INSERT_SQL, [synthetic.insert_params(r) for r in yj_rows])
        else:
            await conn.execute("update app.reports set archived_at = now() where is_synthetic and archived_at is null and area_id = any(%s)", (list(YAJANG_IDS),))
        await conn.execute(
            "insert into app.replies (report_id, lang, approved_text, approved_kind, approved_at) "
            "select r.id, 'ko', '민원을 내 주셔서 고맙습니다. 해당 가게에 안내했고 조치를 마쳤습니다.', 'final', r.replied_at "
            "from app.reports r where r.is_synthetic and r.status = 'replied' and r.archived_at is null "
            "and not exists (select 1 from app.replies x where x.report_id = r.id)"
        )
        cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and archived_at is null")
        syn = (await cur.fetchone() or {"n": 0})["n"]
        ids: list[str] = []
        for (cat, urg, summary, text), shift in zip(DEMO_CASES, DEMO_DUE_SHIFT_MIN, strict=True):
            code = await _new_demo_code(conn)
            # 열람·조치 기한은 규칙(30분·120분, 긴급 10분·30분)을 그대로 쓰되 기준 시각만 뒤로 밀어 초기화 직후 몇 분 만에 줄줄이
            # '기한 지남'이 되지 않게 한다(시연 자료의 시각만). 회신 기한은 접수 24시간 뒤 그대로라 +20시간·+24시간 시간 이동이 맞는다.
            cur = await conn.execute(
                "with z as (select id, area_id from app.zones where id = 'SS-2'), "
                "st as (select coalesce(array_agg(id), '{}'::uuid[]) as ids from app.stores where zone_id = 'SS-2' and active), "
                "dt as (select s.ack_due, s.action_due, r.reply_due from app.due_times(now() + make_interval(mins => %s), %s::app.urgency) s, app.due_times(now(), %s::app.urgency) r), "
                "ins as (insert into app.reports (public_code, zone_id, area_id, lang, text_masked, summary_ko, category, urgency, rule_category, rule_urgency, ai_source, "
                " ai_attempted_at, status, store_ids, ack_due_at, action_due_at, reply_due_at, is_demo_case) "
                " select %s, z.id, z.area_id, 'ko', %s, %s, %s::app.category, %s::app.urgency, %s::app.category, %s::app.urgency, 'rule', now(), 'assigned', st.ids, "
                " dt.ack_due, dt.action_due, dt.reply_due, true from z, st, dt returning id, store_ids), "
                "ev as (insert into app.report_events (report_id, type, actor_role, detail) select id, 'received', 'system', '{}'::jsonb from ins "
                " union all select id, 'assigned', 'system', jsonb_build_object('stores', cardinality(store_ids)) from ins returning 1), "
                "nt as (insert into app.notifications (report_id, kind, target_role, target_store_id) select ins.id, 'new_report', null, sid from ins, unnest(ins.store_ids) sid "
                " union all select ins.id, 'new_report', 'duty', null from ins union all select ins.id, 'new_report', 'ops', null from ins on conflict do nothing returning 1) "
                "select id from ins",
                (shift, urg, urg, code, text, summary, cat, urg, cat, urg),
            )
            ids.append(str((await cur.fetchone())["id"]))  # type: ignore[index]
        ids.append(await _insert_awaiting_reply_case(conn))
        await _seed_synthetic_events(conn)
        await rebuild_demo_roster(conn, p.user_id)
    body = {"archived": archived, "demo_case_ids": ids, "synthetic_count": syn, "rate_limits_cleared": cleared, "took_ms": int((time.perf_counter() - t0) * 1000)}
    return json_response(body, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/demo/reports/{id}/age")
async def demo_age(rid: RidPath, body: AgeRequest, request: Request, p: Principal = _ops()):
    await require_demo_on()
    try:
        async with db.tx() as conn:
            await conn.execute("select app.demo_age(%s, %s, %s)", (rid, body.minutes, p.user_id))
            d = await load_detail(conn, rid, p)
    except psycopg.errors.NoDataFound:
        raise ApiError(404, "NOT_FOUND") from None
    except psycopg.errors.RaiseException as e:
        if "not_demo_case" in str(e):
            raise ApiError(409, "CONFLICT_STATE", "시연 민원만 시간을 옮길 수 있어요.") from None
        raise ApiError(404, "NOT_FOUND") from None
    await push.push_now([rid])  # +20·+24시간 기한 알림·자치구 인계를 바로
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/demo/device")
async def demo_device(body: DeviceRequest, request: Request, p: Principal = _ops()):
    await require_demo_on()
    did = device_cookie(request) or f"team-{p.user_id}-{body.label}"
    exp = datetime.now(UTC) + timedelta(seconds=TEAM_MAX_AGE)
    async with db.tx() as conn:
        await conn.execute(
            "insert into app.team_devices (device_hash, label, created_by, expires_at) values (%s, %s, %s, %s) "
            "on conflict (device_hash) do update set label = excluded.label, expires_at = excluded.expires_at",
            (device_hash(did), body.label, p.user_id, exp),
        )
    resp = JSONResponse({"label": body.label, "expires_at": iso(exp)}, headers={"Cache-Control": "no-store"})
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp.set_cookie(TEAM_COOKIE, sign_team_cookie(), max_age=TEAM_MAX_AGE, httponly=True, secure=secure, samesite="lax", path="/")
    return resp


SBX_TTL_MIN = 30


class SandboxStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=500)
    lang: Literal["ko", "en", "zh", "ja"]


class SandboxStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["ack", "resolve", "draft", "approve"]
    resolve_code: Literal["warned", "cleaned", "not_applicable", "cannot_handle"] | None = None
    reply_text: str | None = Field(default=None, max_length=600)


async def _sandbox_on() -> None:
    feats = await appsettings.get("features", {}) or {}
    d = await appsettings.get("demo", {}) or {}
    if not (feats.get("sandbox") and d.get("enabled")):
        raise ApiError(404, "NOT_FOUND")


def _sbx_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


async def _sbx_state(conn: Any, sid: UUID, token: str, step: str, expires_at: datetime, report_id: UUID, draft: dict[str, Any] | None) -> dict[str, Any]:
    cur = await conn.execute(STATUS_SQL.replace(" and not r.is_sandbox", "").replace("r.public_code = %s", "r.id = %s"), (report_id,))
    r = await cur.fetchone()
    poll = await appsettings.get("poll", {}) or {}
    return {
        "sid": str(sid), "sandbox_token": token, "expires_at": iso(expires_at), "step": step,
        "report": {**build_public_status(r, poll, datetime.now(UTC)), "server_time": iso(datetime.now(UTC))}, "draft": draft,
    }


# 행사장은 여러 사람이 공인 IP 하나를 같이 쓴다. 한도가 10회면 11번째 방문자부터 첫 단추에서 막힌다.
# 체험은 유료 AI를 부르지 않는다(낱말 규칙). 접수 시연 한도(IP 10분 300회)보다 낮게 둔다.
SBX_IP_10M = 200


@router.post("/api/v1/demo/sandbox")
async def sandbox_start(body: SandboxStartRequest, request: Request):
    await _sandbox_on()
    await enforce_db(request, "sbx", SBX_IP_10M, 600, per="ip")  # POST 한도는 DB로 센다. 인스턴스 메모리는 운영에서 인스턴스마다 따로 센다
    text = normalize(body.text)
    if not text:
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "text", "reason": "empty"}])
    masked, _ = mask_pii_regex(text)
    rule = rule_classify(masked)
    token = "sbx_" + secrets.token_hex(16)
    code = "SS2-" + "".join(secrets.choice(CROCKFORD) for _ in range(4))
    async with db.tx() as conn:
        cur = await conn.execute(
            "with z as (select id, area_id from app.zones where id = 'SS-2'), dt as (select * from app.due_times(now(), %(urg)s::app.urgency)), "
            "ins as (insert into app.reports (public_code, zone_id, area_id, lang, text_masked, category, urgency, rule_category, rule_urgency, ai_source, ai_attempted_at, "
            " status, store_ids, ack_due_at, action_due_at, reply_due_at, is_sandbox) "
            " select %(code)s, z.id, z.area_id, %(lang)s, %(text)s, %(cat)s::app.category, %(urg)s::app.urgency, %(cat)s::app.category, %(urg)s::app.urgency, 'rule', now(), "
            " 'assigned', '{}'::uuid[], dt.ack_due, dt.action_due, dt.reply_due, true from z, dt returning id), "
            "ses as (insert into app.sandbox_sessions (report_id, token_hash, expires_at) select id, %(th)s, now() + make_interval(mins => %(ttl)s) from ins returning sid, expires_at, step) "
            "select ins.id, ses.sid, ses.expires_at, ses.step from ins, ses",
            {"urg": rule.urgency, "code": code, "lang": body.lang, "text": masked[:500], "cat": rule.category, "th": _sbx_hash(token), "ttl": SBX_TTL_MIN},
        )
        row = await cur.fetchone()
        assert row is not None
        state = await _sbx_state(conn, row["sid"], token, row["step"], row["expires_at"], row["id"], None)
    return json_response(state, 201)


@router.post("/api/v1/demo/sandbox/{sid}/step")
async def sandbox_step(sid: UUID, body: SandboxStepRequest, request: Request, x_sandbox_token: Annotated[str, Header(min_length=32, max_length=64)]):
    await _sandbox_on()
    async with db.tx() as conn:
        cur = await conn.execute(
            "select s.sid, s.report_id, s.token_hash, s.step, s.expires_at, r.lang, r.category::text as category, r.resolve_code::text as resolve_code, r.status::text as status "
            "from app.sandbox_sessions s join app.reports r on r.id = s.report_id where s.sid = %s and r.is_sandbox for update of s",
            (sid,),
        )
        ses = await cur.fetchone()
        if ses is None or not hmac.compare_digest(bytes(ses["token_hash"]), _sbx_hash(x_sandbox_token)) or ses["expires_at"] < datetime.now(UTC):
            raise ApiError(404, "NOT_FOUND")
        rid, step = ses["report_id"], ses["step"]
        draft: dict[str, Any] | None = None
        order = {"ack": ("reported", "acked"), "resolve": ("acked", "resolved"), "draft": ("resolved", "drafted"), "approve": ("drafted", "replied")}
        need, nxt = order[body.action]
        if step != need:
            raise ApiError(409, "CONFLICT_STATE", "체험 순서(열람 → 조치 → 초안 → 승인)를 따라 주세요.")
        if body.action == "ack":
            await conn.execute("update app.reports set status = 'acked', acked_at = now() where id = %s", (rid,))
        elif body.action == "resolve":
            await conn.execute("update app.reports set status = 'resolved', resolved_at = now(), resolve_code = %s::app.resolve_code where id = %s", (body.resolve_code or "cleaned", rid))
        elif body.action == "draft":
            text, text_ko = default_reply(ses["category"], "final", ses["lang"], ses["resolve_code"])
            now = datetime.now(UTC)
            await conn.execute("insert into app.replies (report_id, lang, draft_text, draft_text_ko, draft_source, draft_created_at) values (%s,%s,%s,%s,'template', %s)", (rid, ses["lang"], text, text_ko, now))
            draft = {"text": text, "lang": ses["lang"], "text_ko": text_ko, "source": "template", "created_at": iso(now), "latency_ms": None}
        else:
            cur = await conn.execute("select id, draft_text, draft_text_ko from app.replies where report_id = %s and approved_at is null order by id desc limit 1", (rid,))
            dr = await cur.fetchone()
            text = body.reply_text or (dr["draft_text"] if dr else "")
            issues = validate_reply(text, ses["lang"])
            if issues:
                raise ApiError(422, "REPLY_REJECTED", fields=issues)
            if dr is None:
                raise ApiError(409, "CONFLICT_STATE")
            await conn.execute("update app.replies set approved_text = %s, approved_text_ko = %s, approved_kind = 'final', approved_at = now() where id = %s", (text, dr["draft_text_ko"], dr["id"]))
            await conn.execute("update app.reports set status = 'replied', replied_at = now() where id = %s", (rid,))
        await conn.execute("update app.sandbox_sessions set step = %s where sid = %s", (nxt, sid))
        if body.action == "approve":
            cur = await conn.execute("select draft_text as text, lang, draft_text_ko as text_ko, draft_created_at from app.replies where report_id = %s order by id desc limit 1", (rid,))
            dr2 = await cur.fetchone()
            if dr2:
                draft = {"text": dr2["text"], "lang": dr2["lang"], "text_ko": dr2["text_ko"], "source": "template", "created_at": iso(dr2["draft_created_at"]), "latency_ms": None}
        state = await _sbx_state(conn, sid, x_sandbox_token, nxt, ses["expires_at"], rid, draft)
    return json_response(state, 200)
