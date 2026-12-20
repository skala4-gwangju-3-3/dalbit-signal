"""직원 신고 API: 목록·상세·열람·조치·되돌리기·재분류·가리기·회신·인계·숨김."""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core import appsettings, db
from app.core.auth import DUTY_OPS, STAFF, Principal, require_roles
from app.core.errors import ApiError
from app.core.http import PRIVATE_NO_STORE, client_ip, iso, json_response, key_hash
from app.core.ratelimit import enforce_db, mem_hit, rl_headers
from app.domain.mail import service as mail
from app.domain.push import service as push
from app.domain.reports import view
from app.domain.reports.redact import redact_text

log = logging.getLogger("dalbit.staff")
router = APIRouter()
RidPath = Annotated[UUID, Path(alias="id")]

Category = Literal["noise", "trash", "passage", "smoking", "outdoor_area", "safety", "other"]
Urgency = Literal["urgent", "normal", "low"]
ResolveCode = Literal["warned", "cleaned", "not_applicable", "cannot_handle"]
HideReason = Literal["spam", "abuse", "duplicate", "test"]
UNDO_WINDOW_S = 10


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: ResolveCode
    memo: str | None = Field(default=None, max_length=200)


class UndoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: int


class ReassignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Category | None = None
    urgency: Urgency | None = None
    store_ids: list[UUID] | None = Field(default=None, max_length=5)
    summary_ko: str | None = Field(default=None, min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=200)


class Span(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: int = Field(ge=0)
    end: int = Field(ge=1)


class MaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spans: list[Span] = Field(min_length=1, max_length=10)


class ReplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=5, max_length=600)
    text_ko: str | None = Field(default=None, max_length=600)
    kind: Literal["final", "progress"]


class ReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=200)


class HideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: HideReason
    memo: str | None = Field(default=None, max_length=200)


STAFF_RPM = 600
GUEST_IP_RPM = 1200  # 둘러보기는 IP 기준(auth.py 의 둘러보기 한도와 같다). 행사장은 한 IP를 여럿이 같이 쓴다


def rate_staff(p: Principal, request: Request | None = None) -> None:
    # 계정당 1분 120회면 같은 계정을 3~4대가 열 때(무대·영상·리허설) 429가 났다. 그래서 600으로 둔다.
    # 둘러보기(read_only)는 id를 새로 받으면 한도가 새로 시작하므로 IP로 센다(L24).
    if p.read_only and request is not None:
        key, limit = f"staff:ip:{key_hash(client_ip(request))}", GUEST_IP_RPM
    else:
        key, limit = f"staff:{p.user_id}", STAFF_RPM
    ok, retry = mem_hit(key, limit, 60)
    if not ok:
        raise ApiError(429, "RATE_LIMITED", retry_after_s=retry, headers=rl_headers(limit))


# ---- 읽기 -----------------------------------------------------------------
DETAIL_EXTRA = """
       r.text_masked, r.ai_model, r.ai_cat_p, r.ai_urg_p, r.ai_attempted_at, r.ai_classified_at, r.ai_latency_ms, r.store_ids,
       r.resolve_code::text as resolve_code, r.resolve_memo, r.feedback_score, r.archived_at, r.is_sandbox, r.is_test,
       (select coalesce(jsonb_agg(jsonb_build_object('id', s.id, 'display_name', s.display_name, 'category', s.category, 'is_synthetic', s.is_synthetic,
                'distance_m', round(extensions.st_distance(s.geom::extensions.geography, extensions.st_centroid(zz.geom)::extensions.geography))::int) order by u.o), '[]'::jsonb)
          from unnest(r.store_ids) with ordinality as u(id, o) join app.stores s on s.id = u.id join app.zones zz on zz.id = s.zone_id) as stores_j,
       (select coalesce(jsonb_agg(jsonb_build_object('id', e.id, 'created_at', e.created_at, 'type', e.type, 'actor_role', e.actor_role,
                'actor_id', e.actor_id, 'actor_name', pr.display_name, 'detail', e.detail) order by e.id), '[]'::jsonb)
          from app.report_events e left join app.profiles pr on pr.user_id = e.actor_id where e.report_id = r.id) as events_j,
       (select coalesce(jsonb_agg(jsonb_build_object('lang', rp.lang, 'draft_text', rp.draft_text, 'draft_text_ko', rp.draft_text_ko, 'draft_source', rp.draft_source,
                'draft_created_at', rp.draft_created_at, 'approved_text', rp.approved_text, 'approved_text_ko', rp.approved_text_ko,
                'approved_at', rp.approved_at, 'approved_kind', rp.approved_kind) order by rp.id), '[]'::jsonb)
          from app.replies rp where rp.report_id = r.id) as replies_j
"""
DETAIL_SQL = view.CORE_SELECT.replace("  from app.reports r\n", "," + DETAIL_EXTRA + "  from app.reports r\n", 1) + " where r.id = %s"


def poll_after_ms(poll: dict[str, Any], role: str) -> int:
    """ops·gu는 ops_ms(기본 5초), merchant·duty는 staff_ms(기본 3초). 운영 배율(scale)은 1 이상만 반영."""
    key, default = ("ops_ms", 5000) if role in ("ops", "gu") else ("staff_ms", 3000)
    return int(poll.get(key, default) * max(float(poll.get("scale", 1)), 1))


def _dt(v: Any) -> datetime | None:
    if v is None:
        return None
    return datetime.fromisoformat(v) if isinstance(v, str) else v  # type: ignore[no-any-return]


async def load_detail(conn: Any, rid: UUID, p: Principal, *, strict: bool = False) -> dict[str, Any]:
    """상세 응답을 만든다(문장 한 개). 없으면 404, 가게가 남의 건이면 403.

    strict(상세 조회 GET)이면 보관·샌드박스·시험·숨김 신고는 ops(둘러보기 제외)가 아닌 쪽에 404(L18).
    처리 응답(숨기기 직후 등)은 strict가 아니라 그대로 돌려준다. 샌드박스 체험은 토큰 공개 경로(/demo/sandbox)로 자기 신고를 보므로 이 상세를 쓰지 않는다."""
    cur = await conn.execute(DETAIL_SQL, (rid,))
    r = await cur.fetchone()
    if r is None:
        raise ApiError(404, "NOT_FOUND")
    if p.role == "merchant" and p.store_id not in (r["store_ids"] or []):
        raise ApiError(403, "FORBIDDEN", "이 민원을 볼 권한이 없어요.")
    if not view.area_allowed(p, r["area_id"]):  # 맡은 상권 밖: 있는지도 알려 주지 않는다
        raise ApiError(404, "NOT_FOUND")
    if strict and (p.role != "ops" or p.read_only) and (r.get("archived_at") or r.get("is_sandbox") or r.get("is_test") or r.get("raw_status") == "hidden"):
        raise ApiError(404, "NOT_FOUND")
    stores = [{**s, "id": str(s["id"])} for s in r["stores_j"]]
    ev_rows = r["events_j"]
    review = await appsettings.get("ai_review", {}) or {}
    pii_min = float(review.get("flag_p_min", 0.5))
    see_text = view.can_see_text(p, r, pii_min)
    limited = p.read_only or p.role == "merchant"
    # 글을 못 보는 가게·둘러보기에는 이벤트 자유 입력(reason·memo 등 문자열 값)도 내지 않는다(L37)
    events = [
        {
            "id": int(e["id"]), "at": iso(_dt(e["created_at"])), "type": e["type"], "actor_role": e["actor_role"], "actor_name": e["actor_name"],
            "detail": {k: v for k, v in (e["detail"] or {}).items() if not isinstance(v, str)} if limited and not see_text else (e["detail"] or {}),
        }
        for e in ev_rows
    ]
    guest_hide = limited and not see_text  # 가게·둘러보기에는 글을 못 보는 건(개인정보 의심·판정 없음·표시)의 회신 초안·조치 메모도 내지 않는다(민원 글을 되풀이할 수 있다)
    draft = None
    approved: list[dict[str, Any]] = []
    for rp in r["replies_j"]:
        if rp["approved_at"] is not None:
            approved.append({"text": rp["approved_text"], "lang": rp["lang"], "text_ko": rp["approved_text_ko"], "approved_at": iso(_dt(rp["approved_at"])), "kind": rp["approved_kind"] or "final"})
        elif p.role != "merchant" and not guest_hide and rp["draft_text"]:
            draft = {"text": rp["draft_text"], "lang": rp["lang"], "text_ko": rp["draft_text_ko"], "source": rp["draft_source"] or "template", "created_at": iso(_dt(rp["draft_created_at"]))}
    approved.sort(key=lambda a: str(a["approved_at"]))
    undo_until = None
    for e in reversed(ev_rows):
        if e["type"] in ("acked", "resolved", "undone"):
            if e["type"] != "undone" and e["actor_id"] == str(p.user_id):
                created = _dt(e["created_at"])
                until = (created or datetime.now(UTC)) + timedelta(seconds=UNDO_WINDOW_S)
                if until > datetime.now(UTC):
                    undo_until = until
            break
    text = (redact_text(r["text_masked"]) if limited else r["text_masked"]) if see_text else None  # 가게·둘러보기는 주소도 가려서(M7)
    d = view.detail(
        r, p, pii_min=pii_min, text_masked=text, ai_row=r, stores=stores, events=events, draft=draft, approved=approved,
        resolve_code=r["resolve_code"], resolve_memo=None if guest_hide else r["resolve_memo"], feedback_score=r["feedback_score"], undo_until=undo_until,
    )
    if p.role != "merchant" and await mail.enabled():  # 꺼져 있으면 새 표(0100)를 읽지 않는다. 주소는 내지 않고 대상 여부·통수만
        rm = await mail.detail_state(conn, rid)
        if rm is not None:
            d["reply_mail"] = rm
    return d


@router.get("/api/v1/reports")
async def list_reports(
    request: Request,
    tab: Literal["review", "open", "awaiting_reply", "done", "all"] = "all",
    status: list[str] | None = Query(default=None),
    zone: str | None = Query(default=None, max_length=8),
    since: datetime | None = None,
    include_synthetic: bool = True,
    limit: int = Query(default=100, ge=1, le=200),
    p: Principal = require_roles(*STAFF),
):
    rate_staff(p, request)
    sc, scp = view.scope_sql(p)
    # is_test: 시험이 만들고 보관 처리를 빠뜨린 신고([QA시험] 글)는 목록·개수에서 뺀다(시연 초기화도 보관 처리한다).
    base = " where r.archived_at is null and not r.is_sandbox and not r.is_test and r.status <> 'hidden'" + sc + view.qa_hide_sql(p)
    params: list[Any] = list(scp)
    if not include_synthetic:
        base += " and not r.is_synthetic"
    where = base + view.tab_sql(tab)
    wparams = list(params)
    if status:
        where += " and v.effective_status::text = any(%s)"
        wparams.append(list(status))
    if zone:
        where += " and r.zone_id = %s"
        wparams.append(zone)
    if since is not None:
        where += " and r.updated_at > %s::timestamptz - " + SINCE_OVERLAP  # A-09: 조회보다 먼저 시작해 늦게 커밋된 변경을 다음 조회가 다시 줍는다
        wparams.append(since)
    thr = await appsettings.get("zone_alert", {}) or {}
    win = int(thr.get("window_min", 10))
    threshold = int(thr.get("threshold", 100))
    poll = await appsettings.get("poll", {}) or {}
    pii_min = float(((await appsettings.get("ai_review", {})) or {}).get("flag_p_min", 0.5))
    async with db.tx() as conn:
        cur = await conn.execute(view.CORE_SELECT + where + " order by r.created_at desc limit %s", wparams + [limit])
        rows = await cur.fetchall()
        cur = await conn.execute(
            "select count(*) filter (where r.needs_review and v.effective_status in ('received','assigned','acked','resolved'))::int as review,"
            " count(*) filter (where v.effective_status in ('received','assigned','acked'))::int as open,"
            " count(*) filter (where v.effective_status = 'resolved')::int as awaiting_reply,"
            " count(*) filter (where v.effective_status in ('replied','escalated'))::int as done,"
            " count(*)::int as \"all\" from app.reports r join app.v_report_state v on v.id = r.id" + base,
            params,
        )
        counts = await cur.fetchone()
        removed: list[str] = []
        if since is not None:
            rs, rp = view.scope_sql(p)
            cur = await conn.execute(
                "select r.id from app.reports r where (r.archived_at is not null or r.status = 'hidden' or r.is_test"
                ") and not r.is_sandbox"
                " and r.updated_at > %s::timestamptz - " + SINCE_OVERLAP + rs,
                [since] + rp,
            )
            removed = [str(x["id"]) for x in await cur.fetchall()]
        # 가게에는 자기 가게 구역의 경보만(L21)
        zsql, zp = (" and r.zone_id = (select s.zone_id from app.stores s where s.id = %s)", [p.store_id]) if p.role == "merchant" else ("", [])
        cur = await conn.execute(
            "select r.zone_id, z.name as zone_name, count(*)::int as count_10m from app.reports r join app.zones z on z.id = r.zone_id "
            " where r.created_at > now() - make_interval(mins => %s) and r.archived_at is null and not r.is_sandbox and not r.is_synthetic and not r.is_test "
            + view.qa_hide_sql(p) + zsql + " group by r.zone_id, z.name having count(*) >= %s",
            [win, *zp, threshold],
        )
        alerts = [{**a, "threshold": threshold} for a in await cur.fetchall()]
    body = {
        "items": [view.core(r, p, pii_min) for r in rows],
        "removed_ids": removed,
        "counts": counts,
        "zone_alerts": alerts,
        "server_time": iso(datetime.now(UTC)),
        "poll_after_ms": poll_after_ms(poll, p.role),
    }
    return json_response(body, cache=PRIVATE_NO_STORE)


@router.get("/api/v1/reports/{id}")
async def get_report(rid: RidPath, request: Request, p: Principal = require_roles(*STAFF)):
    rate_staff(p, request)
    async with db.tx() as conn:
        d = await load_detail(conn, rid, p, strict=True)
        cur = await conn.execute("select status::text as s from app.reports where id = %s", (rid,))
        raw = (await cur.fetchone() or {}).get("s")
        if raw != d["status"] and not p.read_only:  # 읽는 시각에 기한이 넘었으면 지금 반영(스케줄러가 멈춰도 같은 결과). 둘러보기는 쓰지 않는다
            await conn.execute("select app.sla_tick(%s)", (rid,))
            d = await load_detail(conn, rid, p, strict=True)
    return json_response(d, cache=PRIVATE_NO_STORE)


# ---- 상태 전이 ---------------------------------------------------------------
# since 조회의 겹침 여유. updated_at 은 트랜잭션 시작 시각이라 server_time 보다 이른 값이 늦게 커밋될 수 있다(웹은 id 로 합쳐 중복은 무해).
SINCE_OVERLAP = "interval '5 seconds'"
LOCK_SQL = (
    "select id, area_id, status::text as status, store_ids, group_id, category::text as category, urgency::text as urgency, created_at, replied_at, "
    " is_demo_case, lang, text_masked, version from app.reports where id = %s and archived_at is null for update"
)


async def lock_report(conn: Any, rid: UUID, p: Principal) -> dict[str, Any]:
    cur = await conn.execute(LOCK_SQL, (rid,))
    r = await cur.fetchone()
    if r is None:
        raise ApiError(404, "NOT_FOUND")
    if p.role == "merchant" and p.store_id not in (r["store_ids"] or []):
        raise ApiError(403, "FORBIDDEN", "이 민원을 처리할 권한이 없어요.")
    if not view.area_allowed(p, r["area_id"]):  # 맡은 상권 밖: 처리하지 못하고 존재도 알리지 않는다
        raise ApiError(404, "NOT_FOUND")
    return r  # type: ignore[no-any-return]


async def _lock_group(conn: Any, rid: UUID) -> None:
    """신고가 묶음에 속하면 묶음 전체(대표 포함)를 `order by id` 로 잠근다. 행을 잠그지 않고 묶음 id 만 먼저 읽는다."""
    cur = await conn.execute("select group_id from app.reports where id = %s", (rid,))
    row = await cur.fetchone()
    root = (row or {}).get("group_id") or rid
    await conn.execute("select id from app.reports where (id = %s or group_id = %s) and archived_at is null order by id for update", (root, root))


async def add_event(conn: Any, rid: UUID, etype: str, p: Principal, detail: dict[str, Any] | None = None) -> int:
    from psycopg.types.json import Jsonb

    cur = await conn.execute(
        "insert into app.report_events (report_id, type, actor_role, actor_id, detail) values (%s, %s, %s, %s, %s) returning id",
        (rid, etype, p.role, p.user_id, Jsonb(detail or {})),
    )
    return int((await cur.fetchone())["id"])  # type: ignore[index]


def conflict(msg: str | None = None, done: bool = False) -> ApiError:
    return ApiError(409, "ALREADY_DONE" if done else "CONFLICT_STATE", msg)


@router.post("/api/v1/reports/{id}/ack")
async def ack_report(rid: RidPath, request: Request, p: Principal = require_roles("merchant", "duty", "ops")):
    rate_staff(p, request)
    async with db.tx() as conn:
        r = await lock_report(conn, rid, p)
        if r["status"] in ("acked", "resolved", "replied"):
            raise conflict("이미 열람한 민원이에요. 화면을 새로 고칩니다.", done=True)
        if r["status"] not in ("received", "assigned"):
            raise conflict("지금 상태에서는 열람할 수 없어요.")
        await conn.execute("update app.reports set status = 'acked', acked_at = now(), version = version + 1 where id = %s", (rid,))
        await add_event(conn, rid, "acked", p)
        d = await load_detail(conn, rid, p)
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/reports/{id}/resolve")
async def resolve_report(rid: RidPath, body: ResolveRequest, request: Request, p: Principal = require_roles("merchant", "duty", "ops")):
    rate_staff(p, request)
    async with db.tx() as conn:
        r = await lock_report(conn, rid, p)
        if r["status"] in ("resolved", "replied"):
            raise conflict("이미 조치한 민원이에요. 화면을 새로 고칩니다.", done=True)
        if r["status"] != "acked":
            raise conflict("열람한 뒤에 조치할 수 있어요.")
        await conn.execute(
            "update app.reports set status = 'resolved', resolved_at = now(), resolve_code = %s, resolve_memo = %s, version = version + 1 where id = %s",
            (body.code, body.memo, rid),
        )
        await add_event(conn, rid, "resolved", p, {"code": body.code})
        d = await load_detail(conn, rid, p)
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/reports/{id}/undo")
async def undo_action(rid: RidPath, body: UndoRequest, request: Request, p: Principal = require_roles("merchant", "duty", "ops")):
    rate_staff(p, request)
    async with db.tx() as conn:
        r = await lock_report(conn, rid, p)
        cur = await conn.execute(
            "select id, type, actor_id, created_at from app.report_events where report_id = %s and type in ('acked','resolved','undone') order by id desc limit 1",
            (rid,),
        )
        e = await cur.fetchone()
        if e is None or e["type"] == "undone" or int(e["id"]) != body.event_id:
            raise conflict("되돌릴 수 있는 작업이 아니에요.")
        if e["actor_id"] != p.user_id:
            raise ApiError(403, "FORBIDDEN", "내가 한 작업만 되돌릴 수 있어요.")
        if datetime.now(UTC) - e["created_at"] > timedelta(seconds=UNDO_WINDOW_S):
            raise conflict("되돌릴 수 있는 시간(10초)이 지났어요.")
        if e["type"] == "acked":
            if r["status"] != "acked":
                raise conflict()
            await conn.execute("update app.reports set status = 'assigned', acked_at = null, version = version + 1 where id = %s", (rid,))
        else:
            if r["status"] != "resolved":
                raise conflict()
            await conn.execute(
                "update app.reports set status = 'acked', resolved_at = null, resolve_code = null, resolve_memo = null, version = version + 1 where id = %s",
                (rid,),
            )
        await add_event(conn, rid, "undone", p, {"event_id": body.event_id, "of": e["type"]})
        d = await load_detail(conn, rid, p)
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/reports/{id}/reassign")
async def reassign_report(rid: RidPath, body: ReassignRequest, request: Request, p: Principal = require_roles(*DUTY_OPS)):
    rate_staff(p, request)
    if body.category is None and body.urgency is None and body.store_ids is None and body.summary_ko is None:
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "category", "reason": "required"}])
    async with db.tx() as conn:
        r = await lock_report(conn, rid, p)
        if r["status"] in ("hidden", "replied"):
            raise conflict()
        sets: list[str] = ["ai_source = 'human'", "needs_review = false", "version = version + 1"]
        params: list[Any] = []
        changed: list[str] = []
        if body.category is not None and body.category != r["category"]:
            sets.append("category = %s::app.category")
            params.append(body.category)
            changed.append("category")
            # 유형이 바뀌면 이전 묶음에서 빠진다(자신이 대표였으면 구성원도 풀어 준다. pipeline._group 과 같은 규칙, L23)
            sets.append("group_id = null")
            await conn.execute("update app.reports set group_id = null, updated_at = now(), version = version + 1 where group_id = %s", (rid,))
        urgency = body.urgency or r["urgency"]
        if body.urgency is not None and body.urgency != r["urgency"]:
            sets.append("urgency = %s::app.urgency")
            params.append(body.urgency)
            changed.append("urgency")
            sets.append("(ack_due_at, action_due_at, reply_due_at) = (select d.ack_due, d.action_due, d.reply_due from app.due_times(created_at, %s::app.urgency) d)")
            params.append(urgency)
        if body.summary_ko is not None:
            sets.append("summary_ko = %s")
            params.append(body.summary_ko)
            changed.append("summary_ko")
        if body.store_ids is not None:
            ids = list(dict.fromkeys(body.store_ids))
            # 신고와 같은 상권의 가게만 붙일 수 있다(L23). 다른 상권 가게에는 민원이 가지 않는다
            cur = await conn.execute(
                "select count(*)::int as n from app.stores s join app.zones z on z.id = s.zone_id where s.id = any(%s) and s.active and z.area_id = %s",
                (ids, r["area_id"]),
            )
            if (await cur.fetchone())["n"] != len(ids):  # type: ignore[index]
                raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "store_ids", "reason": "invalid_value"}])
            sets.append("store_ids = %s::uuid[]")
            params.append(ids)
            changed.append("store_ids")
            if r["status"] == "received" and ids:
                sets.append("status = 'assigned'")
        await conn.execute(f"update app.reports set {', '.join(sets)} where id = %s", params + [rid])
        if body.store_ids is not None:  # 빠진 가게의 아직 열려 있는 알림은 무효로(L23)
            await conn.execute(
                "update app.notifications set voided_at = now() where report_id = %s and voided_at is null and target_store_id is not null"
                " and kind in ('new_report','ack_overdue','action_overdue','reply_due_4h','reply_due_1h','review_needed') and not (target_store_id = any(%s::uuid[]))",
                (rid, list(dict.fromkeys(body.store_ids))),
            )
        if body.store_ids:
            await conn.execute(
                "insert into app.notifications (report_id, kind, target_store_id) select %s, 'new_report', unnest(%s::uuid[]) on conflict do nothing",
                (rid, list(dict.fromkeys(body.store_ids))),
            )
        await add_event(conn, rid, "reassigned", p, {"changed": changed, "reason": body.reason, "from": {"category": r["category"], "urgency": r["urgency"]}})
        d = await load_detail(conn, rid, p)
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/reports/{id}/mask")
async def mask_text(rid: RidPath, body: MaskRequest, request: Request, p: Principal = require_roles(*DUTY_OPS)):
    rate_staff(p, request)
    async with db.tx() as conn:
        r = await lock_report(conn, rid, p)
        text: str = r["text_masked"]
        spans = sorted((s.start, s.end) for s in body.spans)
        prev_end = 0
        for a, b in spans:
            if b <= a or b > len(text) or a < prev_end:
                raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "spans", "reason": "invalid_value"}])
            prev_end = b
        chars = list(text)
        for a, b in spans:
            chars[a:b] = ["○"] * (b - a)
        new_text = "".join(chars)
        # 요약(summary_ko)은 원문 첫 문장을 따오므로 가린 글로 다시 만든다. 미승인 회신 초안도 원문을 되풀이할 수 있어 비운다(M3).
        # 이미 승인·발송된 회신은 건드리지 않는다.
        from app.domain.ai.intake import make_summary_ko
        from app.domain.ai.pipeline import FOREIGN_FALLBACK_SUMMARY

        summary = make_summary_ko(new_text) if r["lang"] == "ko" else FOREIGN_FALLBACK_SUMMARY
        await conn.execute("update app.reports set text_masked = %s, summary_ko = %s, version = version + 1 where id = %s", (new_text, summary, rid))
        await conn.execute("update app.replies set draft_text = null, draft_text_ko = null where report_id = %s and approved_at is null", (rid,))
        await add_event(conn, rid, "masked", p, {"spans": len(spans), "summary_rebuilt": True})
        d = await load_detail(conn, rid, p)
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/reports/{id}/reply-draft")
async def create_reply_draft(rid: RidPath, request: Request, p: Principal = require_roles(*DUTY_OPS)):
    await enforce_db(request, "draft", 10, 60, ident=f"u:{p.user_id}")  # 유료 AI를 부르는 POST → DB 한도
    async with db.tx() as conn:
        cur = await conn.execute("select status::text as status, area_id from app.reports where id = %s and archived_at is null", (rid,))
        r = await cur.fetchone()
    if r is None or not view.area_allowed(p, r["area_id"]):
        raise ApiError(404, "NOT_FOUND")
    from app.domain.ai import pipeline

    draft = await pipeline.draft_reply(rid, p.user_id)
    return json_response(draft, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/reports/{id}/reply")
async def approve_reply(rid: RidPath, body: ReplyRequest, request: Request, p: Principal = require_roles(*DUTY_OPS)):
    rate_staff(p, request)
    from app.domain.ai.templates import validate_reply

    async with db.tx() as conn:
        # 잠금 순서(A-10): 묶음 전체를 id 순으로 한 번에 잠근 뒤 자기 행을 확인한다. 자기 행을 먼저 잠그면 같은 묶음의 두 건을 동시에 승인할 때 교착한다.
        await _lock_group(conn, rid)
        r = await lock_report(conn, rid, p)
        issues = validate_reply(body.text, r["lang"])
        if not issues and body.text_ko:  # 시민에게 보이는 한국어 번역도 같은 검사를 통과해야 한다(L20)
            issues = validate_reply(body.text_ko, "ko")
        if issues:
            raise ApiError(422, "REPLY_REJECTED", _reply_message(issues[0]["reason"]), fields=issues)
        if r["status"] == "replied":  # 최종 회신 뒤에는 종류와 무관하게 막는다(A-11: 진행 안내가 최종 회신을 덮으면 시민 화면·메일이 어긋난다)
            raise conflict("이미 회신했어요.", done=True)
        if r["status"] == "hidden":
            raise conflict()
        if body.kind == "final" and r["status"] not in ("resolved", "escalated"):
            raise conflict("조치를 마친 뒤에 최종 회신을 보낼 수 있어요. 지금은 '진행 상황 안내'로 보내 주세요.")
        root = r["group_id"] or rid
        cur = await conn.execute(
            "select id, status::text as status, lang from app.reports where (id = %s or group_id = %s) and archived_at is null and status not in ('hidden','replied') for update",
            (root, root),
        )
        members = await cur.fetchall()
        if not any(m["id"] == rid for m in members):
            members.append({"id": rid, "status": r["status"], "lang": r["lang"]})
        for m in members:
            # 묶음의 다른 신고는 조치가 끝났을 때(resolved·escalated)만 최종 회신이 된다. 아니면 같은 글을 '진행 안내'로 단다
            # (같은 회신이 달리되 민원인에게 '회신 완료'·만족도를 먼저 보여 주지 않는다. 운영 시험에서 재현).
            kind = body.kind if (m["id"] == rid or m["status"] in ("resolved", "escalated")) else "progress"
            cur = await conn.execute(
                "update app.replies set approved_text = %s, approved_text_ko = %s, approved_kind = %s, approved_by = %s, approved_at = now() "
                " where id = (select id from app.replies where report_id = %s and approved_at is null order by id desc limit 1) returning id",
                (body.text, body.text_ko, kind, p.user_id, m["id"]),
            )
            if await cur.fetchone() is None:
                await conn.execute(
                    "insert into app.replies (report_id, lang, approved_text, approved_text_ko, approved_kind, approved_by, approved_at) values (%s,%s,%s,%s,%s,%s, now())",
                    (m["id"], m["lang"], body.text, body.text_ko, kind, p.user_id),
                )
            new_status = "replied" if (kind == "final" and m["status"] in ("resolved", "escalated")) else m["status"]
            await conn.execute(
                "update app.reports set status = %s::app.report_status, replied_at = coalesce(replied_at, now()), version = version + 1 where id = %s",
                (new_status, m["id"]),
            )
            await add_event(conn, m["id"], "replied" if kind == "final" else "progress_replied", p, {"kind": kind, "group": len(members) > 1})
            # 민원인이 이 신고의 회신 알림을 켰으면 한 번만(같은 신고·같은 종류는 다시 안 보냄)
            await conn.execute(
                "insert into app.resident_pushes (report_id, kind) select %s, %s"
                " where exists (select 1 from app.push_subscriptions s where s.report_id = %s) on conflict do nothing",
                (m["id"], kind, m["id"]),
            )
        d = await load_detail(conn, rid, p)
    mids = [m["id"] for m in members]
    await asyncio.gather(push.push_now(mids), mail.send_now(mids))  # 민원인이 이메일을 적었으면 회신 메일도(대기는 DB 트리거가 넣었다)
    return json_response(d, cache=PRIVATE_NO_STORE)


def _reply_message(reason: str) -> str:
    return {
        "contains_phone": "회신에 전화번호가 들어 있어 보낼 수 없어요.",
        "contains_address": "회신에 주소가 들어 있어 보낼 수 없어요.",
        "contains_money": "회신에 금액·보상 내용이 들어 있어 보낼 수 없어요.",
        "contains_promise": "회신에 확정할 수 없는 약속이 들어 있어 보낼 수 없어요.",
        "contains_link": "회신에 링크가 들어 있어 보낼 수 없어요.",
        "contains_pii": "회신에 개인정보가 들어 있어 보낼 수 없어요.",
    }.get(reason, "회신 문구를 확인해 주세요.")


@router.post("/api/v1/reports/{id}/escalate")
async def escalate_report(rid: RidPath, body: ReasonRequest, request: Request, p: Principal = require_roles(*DUTY_OPS)):
    rate_staff(p, request)
    async with db.tx() as conn:
        r = await lock_report(conn, rid, p)
        if r["status"] in ("escalated", "hidden", "replied"):
            raise conflict("이미 처리된 민원이에요.", done=r["status"] == "escalated")
        await conn.execute("update app.reports set status = 'escalated', escalated_at = now(), version = version + 1 where id = %s", (rid,))
        await add_event(conn, rid, "escalated", p, {"reason": body.reason, "manual": True})
        await conn.execute("select app.notify(%s, 'escalated', 'gu')", (rid,))
        d = await load_detail(conn, rid, p)
    await asyncio.gather(push.push_now([rid]), mail.send_now([rid]))  # 자치구 기기 + 민원인 메일(지자체 이관 안내)
    return json_response(d, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/reports/{id}/hide")
async def hide_report(rid: RidPath, body: HideRequest, request: Request, p: Principal = require_roles(*DUTY_OPS)):
    rate_staff(p, request)
    async with db.tx() as conn:
        r = await lock_report(conn, rid, p)
        if r["status"] == "hidden":
            raise conflict("이미 숨긴 민원이에요.", done=True)
        await conn.execute(
            "update app.reports set status = 'hidden', hidden_at = now(), hide_reason = %s::app.hide_reason, is_flagged = true, flag_reason = %s, version = version + 1 where id = %s",
            (body.reason, body.memo, rid),
        )
        await conn.execute(
            "update app.notifications set voided_at = now() where report_id = %s and voided_at is null and kind in ('new_report','ack_overdue','action_overdue','reply_due_4h','reply_due_1h','review_needed')",
            (rid,),
        )
        await add_event(conn, rid, "hidden", p, {"reason": body.reason})
        d = await load_detail(conn, rid, p)
    return json_response(d, cache=PRIVATE_NO_STORE)

