"""시연 도구: 초기화·시간 이동·팀 기기 등록(ops + settings.demo.enabled, 아니면 404). 셀프 체험은 스위치가 꺼져 있으면 404."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta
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
    ("noise", "urgent", "가게 앞에서 30분째 고성이 이어진다는 신고", "가게 앞에서 30분째 고성이 이어져요"),
    ("trash", "normal", "골목에 쓰레기가 쌓여 냄새가 난다는 신고", "골목에 쓰레기가 쌓여서 냄새가 심해요"),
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
DEMO_ROSTER_HOURS = 8


async def rebuild_demo_roster(conn: Any, actor: UUID | None, now: datetime | None = None) -> int:
    """성수·건대의 '지금부터 8시간' 근무 칸을 무대 휴대폰 당번(settings.demo_duty.primary)=주, backup=예비로 다시 만든다.
    겹치는 칸은 잘라 낸다(앞 칸은 지금에서 끝, 뒤 칸은 8시간 뒤부터). 계정이 없으면 건드리지 않는다."""
    dd = await appsettings.get("demo_duty", {}) or {}
    primary, backup = dd.get("primary"), dd.get("backup")
    if not primary:
        return 0
    cur = await conn.execute("select user_id from app.profiles where user_id = any(%s::uuid[]) and role = 'duty' and active", ([primary, backup or primary],))
    ok = {str(r["user_id"]) for r in await cur.fetchall()}
    if primary not in ok:
        return 0
    backup = backup if backup in ok and backup != primary else None
    t0 = (now or datetime.now(UTC)).replace(second=0, microsecond=0)
    t1 = t0 + timedelta(hours=DEMO_ROSTER_HOURS)
    a = DEMO_ROSTER_AREAS
    cur = await conn.execute("select count(*)::int as n from app.duty_roster where area_id = any(%s) and starts_at < %s and ends_at > %s", (a, t1, t0))
    before = (await cur.fetchone() or {"n": 0})["n"]
    # 앞서 초기화가 만든 칸(roster_changes 'demo_reset' 과 created_at 이 같은 칸)이 지금을 지나고 있으면 자르지 않고 지운다.
    # 자르면 초기화할 때마다 1~3분짜리 칸이 하나씩 남는다(운영 QA 12/18 02:41~02:48 에 8줄). 원래 근무표 칸은 건드리지 않는다.
    await conn.execute(
        "delete from app.duty_roster d where d.area_id = any(%s) and d.ends_at > %s and exists (select 1 from app.roster_changes rc "
        "where rc.reason = 'demo_reset' and rc.area_id = d.area_id and rc.created_at = d.created_at)",
        (a, t0),
    )
    await conn.execute(
        "insert into app.duty_roster (area_id, starts_at, ends_at, user_id, backup_user_id, created_at) "
        "select area_id, %s, ends_at, user_id, backup_user_id, created_at from app.duty_roster where area_id = any(%s) and starts_at < %s and ends_at > %s",
        (t1, a, t0, t1),
    )
    await conn.execute("update app.duty_roster set ends_at = %s where area_id = any(%s) and starts_at < %s and ends_at > %s", (t0, a, t0, t0))
    await conn.execute("update app.duty_roster set starts_at = %s where area_id = any(%s) and starts_at >= %s and starts_at < %s and ends_at > %s", (t1, a, t0, t1, t1))
    await conn.execute("delete from app.duty_roster where area_id = any(%s) and starts_at >= %s and ends_at <= %s", (a, t0, t1))
    await conn.execute("delete from app.duty_roster where area_id = any(%s) and ends_at - starts_at < interval '15 minutes'", (a,))
    async with conn.cursor() as c2:
        await c2.executemany(
            "insert into app.duty_roster (area_id, starts_at, ends_at, user_id, backup_user_id) values (%s, %s, %s, %s, %s)",
            [(x, t0, t1, primary, backup) for x in a],
        )
        await c2.executemany(
            "insert into app.roster_changes (area_id, from_at, to_at, actor_id, reason, before_n, after_n) values (%s, %s, %s, %s, 'demo_reset', %s, 1)",
            [(x, t0, t1, actor, before) for x in a],
        )
    return len(a)


@router.post("/api/v1/demo/reset")
async def demo_reset(request: Request, p: Principal = _ops()):
    await require_demo_on()
    t0 = time.perf_counter()
    rows = synthetic.build_rows()
    async with db.tx() as conn:
        cur = await conn.execute("update app.reports set archived_at = now() where archived_at is null and not is_synthetic")
        archived = cur.rowcount
        await conn.execute("update app.notifications set voided_at = now() where voided_at is null and report_id in (select id from app.reports where archived_at is not null)")
        cur = await conn.execute("delete from app.rate_limits")
        cleared = cur.rowcount
        # 기존 5곳 120건(1기 yj-* 제외)
        cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and archived_at is null and area_id <> all(%s)", (list(YAJANG_IDS),))
        have = (await cur.fetchone() or {"n": 0})["n"]
        if have < synthetic.COUNT:
            cur = await conn.execute("update app.reports set archived_at = now() where is_synthetic and archived_at is null and area_id <> all(%s)", (list(YAJANG_IDS),))
            async with conn.cursor() as c2:
                await c2.executemany(synthetic.INSERT_SQL, [synthetic.insert_params(r) for r in rows])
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
            "select r.id, 'ko', '신고해 주셔서 고맙습니다. 해당 가게에 안내했고 조치를 마쳤습니다.', 'final', r.replied_at "
            "from app.reports r where r.is_synthetic and r.status = 'replied' and r.archived_at is null "
            "and not exists (select 1 from app.replies x where x.report_id = r.id)"
        )
        cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and archived_at is null")
        syn = (await cur.fetchone() or {"n": 0})["n"]
        ids: list[str] = []
        for cat, urg, summary, text in DEMO_CASES:
            # 시연 신고 번호: 'SS2-D' + 무작위 3자. 보관된 예전 시연 건과 겹치면 다시 뽑는다(예전 방식은 시각 기반 704가지라
            # 초기화를 여러 번 하면 reports_public_code_key 충돌로 500이 났다. 운영 종단 시험에서 재현).
            for _ in range(20):
                code = "SS2-D" + "".join(secrets.choice(CROCKFORD) for _ in range(3))
                cur = await conn.execute("select 1 from app.reports where public_code = %s", (code,))
                if await cur.fetchone() is None:
                    break
            else:
                raise ApiError(500, "INTERNAL", "시연 신고 번호를 만들지 못했어요. 다시 눌러 주세요.")
            cur = await conn.execute(
                "with z as (select id, area_id from app.zones where id = 'SS-2'), "
                "st as (select coalesce(array_agg(id), '{}'::uuid[]) as ids from app.stores where zone_id = 'SS-2' and active), "
                "dt as (select * from app.due_times(now(), %s::app.urgency)), "
                "ins as (insert into app.reports (public_code, zone_id, area_id, lang, text_masked, summary_ko, category, urgency, rule_category, rule_urgency, ai_source, "
                " ai_attempted_at, status, store_ids, ack_due_at, action_due_at, reply_due_at, is_demo_case) "
                " select %s, z.id, z.area_id, 'ko', %s, %s, %s::app.category, %s::app.urgency, %s::app.category, %s::app.urgency, 'rule', now(), 'assigned', st.ids, "
                " dt.ack_due, dt.action_due, dt.reply_due, true from z, st, dt returning id, store_ids), "
                "ev as (insert into app.report_events (report_id, type, actor_role, detail) select id, 'received', 'system', '{}'::jsonb from ins "
                " union all select id, 'assigned', 'system', jsonb_build_object('stores', cardinality(store_ids)) from ins returning 1), "
                "nt as (insert into app.notifications (report_id, kind, target_role, target_store_id) select ins.id, 'new_report', null, sid from ins, unnest(ins.store_ids) sid "
                " union all select ins.id, 'new_report', 'duty', null from ins union all select ins.id, 'new_report', 'ops', null from ins on conflict do nothing returning 1) "
                "select id from ins",
                (urg, code, text, summary, cat, urg, cat, urg),
            )
            ids.append(str((await cur.fetchone())["id"]))  # type: ignore[index]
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
            raise ApiError(409, "CONFLICT_STATE", "시연 신고만 시간을 옮길 수 있어요.") from None
        raise ApiError(404, "NOT_FOUND") from None
    await push.push_now([rid])  # +20·+24시간 기한 알림·자치구 인계를 바로
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/demo/device")
async def demo_device(body: DeviceRequest, request: Request, p: Principal = _ops()):
    await require_demo_on()
    did = request.cookies.get("dalbit_did") or f"team-{p.user_id}-{body.label}"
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
