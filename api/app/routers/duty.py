"""당번표: 지금 당번·다음 당번·빈 시간(duty/now), 근무 칸 보기·통째 바꾸기(duty/roster). 계약: contracts/openapi.yaml.

근무 칸은 app.duty_roster. 알림 받는 사람 계산(app.push_recipients)과 교대 알림(app.roster_tick)이 같은 표를 본다.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core import db
from app.core.areas import AREA_ORDER, AreaId, ensure_visible, known, known_strict
from app.core.auth import STAFF, Principal, require_roles
from app.core.errors import ApiError
from app.core.http import PRIVATE_NO_STORE, iso, json_response
from app.core.ratelimit import mem_hit, rl_headers

router = APIRouter()
GAP_HORIZON = timedelta(hours=12)
MAX_PUT_SPAN = timedelta(days=8)
MAX_GET_SPAN = timedelta(days=31)
MIN_SHIFT = timedelta(minutes=15)
MAX_SHIFT = timedelta(hours=24)

SHIFT_COLS = (
    "d.id, d.area_id, d.starts_at, d.ends_at, d.user_id, pu.display_name as user_name, d.backup_user_id, pb.display_name as backup_user_name"
)
SHIFT_FROM = " from app.duty_roster d join app.profiles pu on pu.user_id = d.user_id left join app.profiles pb on pb.user_id = d.backup_user_id"


def shift_json(s: dict[str, Any] | None) -> dict[str, Any] | None:
    if s is None:
        return None
    return {
        "id": int(s["id"]), "area_id": s["area_id"], "starts_at": iso(s["starts_at"]), "ends_at": iso(s["ends_at"]),
        "user_id": str(s["user_id"]), "user_name": s["user_name"],
        "backup_user_id": str(s["backup_user_id"]) if s["backup_user_id"] else None, "backup_user_name": s["backup_user_name"],
    }


def _aware(v: datetime, field: str) -> datetime:
    if v.tzinfo is None:
        raise ApiError(422, "VALIDATION_FAILED", "시각에 시간대(+09:00 또는 Z)를 붙여 주세요.", fields=[{"field": field, "reason": "invalid_value"}])
    return v.astimezone(UTC)


def _rate(p: Principal) -> None:
    ok, retry = mem_hit(f"duty:{p.user_id}", 120, 60)
    if not ok:
        raise ApiError(429, "RATE_LIMITED", retry_after_s=retry, headers=rl_headers(120))


async def duty_now_items(conn: Any, area_ids: list[str], me: UUID, now: datetime) -> list[dict[str, Any]]:
    cur = await conn.execute(
        "select a.id, a.name, app.roster_used(a.id, %s) as used from app.areas a where a.id = any(%s) order by array_position(%s::text[], a.id)",
        (now, area_ids, AREA_ORDER),
    )
    areas = await cur.fetchall()
    cur = await conn.execute(
        f"select {SHIFT_COLS}{SHIFT_FROM} where d.area_id = any(%s) and d.ends_at > %s and d.starts_at < %s order by d.area_id, d.starts_at",
        (area_ids, now, now + timedelta(days=8)),
    )
    shifts = await cur.fetchall()
    cur = await conn.execute(
        "select a.id as area_id, g.starts_at, g.ends_at from app.areas a, lateral app.duty_gaps(a.id, %s, %s) g "
        " where a.id = any(%s) and app.roster_used(a.id, %s) order by a.id, g.starts_at",
        (now, now + GAP_HORIZON, area_ids, now),
    )
    gaps = await cur.fetchall()
    out = []
    for a in areas:
        mine = [s for s in shifts if s["area_id"] == a["id"]]
        cur_s = next((s for s in mine if s["starts_at"] <= now < s["ends_at"]), None)
        nxt = next((s for s in mine if s["starts_at"] > now and s is not cur_s), None)
        me_on = "none"
        if cur_s is not None:
            me_on = "primary" if cur_s["user_id"] == me else ("backup" if cur_s["backup_user_id"] == me else "none")
        out.append({
            "area_id": a["id"], "area_name": a["name"], "roster_used": bool(a["used"]),
            "current": shift_json(cur_s), "next": shift_json(nxt),
            "gaps": [{"starts_at": iso(max(g["starts_at"], now)), "ends_at": iso(min(g["ends_at"], now + GAP_HORIZON))} for g in gaps if g["area_id"] == a["id"]],
            "me_on_duty": me_on,
        })
    return out


@router.get("/api/v1/duty/now")
async def get_duty_now(request: Request, p: Principal = require_roles(*STAFF)):
    _rate(p)
    now = datetime.now(UTC)
    async with db.tx() as conn:
        area_ids = known(p.area_ids) if p.role == "ops" else known_strict(p.area_ids)  # 맡은 상권이 없으면 전체가 아니라 아무것도 안 준다(L02)
        items = await duty_now_items(conn, area_ids, p.user_id, now) if area_ids else []
    return json_response({"items": items, "server_time": iso(now)}, cache=PRIVATE_NO_STORE)


def _check_area(p: Principal, area_id: str) -> None:
    if area_id not in (p.area_ids or []):
        raise ApiError(403, "FORBIDDEN", "맡은 상권이 아니에요.")


async def roster_body(conn: Any, area_id: str, frm: datetime, to: datetime) -> dict[str, Any]:
    cur = await conn.execute(
        f"select {SHIFT_COLS}{SHIFT_FROM} where d.area_id = %s and d.starts_at < %s and d.ends_at > %s order by d.starts_at",
        (area_id, to, frm),
    )
    items = [shift_json(s) for s in await cur.fetchall()]
    cur = await conn.execute(
        "select p.user_id, p.display_name, p.area_ids,"
        " (select count(*)::int from app.push_subscriptions s where s.user_id = p.user_id) as push_devices"
        " from app.profiles p where p.role = 'duty' and p.active and %s = any(p.area_ids) order by p.display_name, p.user_id",
        (area_id,),
    )
    people = [
        {"user_id": str(x["user_id"]), "display_name": x["display_name"], "area_ids": [a for a in (x["area_ids"] or []) if a in AREA_ORDER],
         "push_devices": int(x["push_devices"])}
        for x in await cur.fetchall()
    ]
    return {"area_id": area_id, "from": iso(frm), "to": iso(to), "items": items, "people": people, "server_time": iso(datetime.now(UTC))}


@router.get("/api/v1/duty/roster")
async def get_duty_roster(
    request: Request,
    area_id: AreaId,
    frm: datetime = Query(alias="from"),
    to: datetime = Query(),
    p: Principal = require_roles("duty", "ops", "gu"),
):
    _rate(p)
    frm, to = _aware(frm, "from"), _aware(to, "to")
    if to <= frm or to - frm > MAX_GET_SPAN:
        raise ApiError(422, "VALIDATION_FAILED", "기간을 확인해 주세요(최대 31일).", fields=[{"field": "to", "reason": "invalid_value"}])
    await ensure_visible(area_id)
    _check_area(p, area_id)
    async with db.tx() as conn:
        body = await roster_body(conn, area_id, frm, to)
    return json_response(body, cache=PRIVATE_NO_STORE)


class ShiftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_at: datetime
    ends_at: datetime
    user_id: UUID
    backup_user_id: UUID | None = None


class DutyRosterPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    area_id: AreaId
    frm: datetime = Field(alias="from")
    to: datetime
    shifts: list[ShiftIn] = Field(max_length=60)


def _bad(field: str, msg: str) -> ApiError:
    return ApiError(422, "VALIDATION_FAILED", msg, fields=[{"field": field, "reason": "invalid_value"}])


def validate_shifts(frm: datetime, to: datetime, shifts: list[ShiftIn]) -> list[tuple[datetime, datetime, UUID, UUID | None]]:
    """기간 안·길이 15분~24시간·서로 안 겹침·주와 예비가 다른 사람. 어기면 422(무엇이 틀렸는지 문장으로)."""
    if to <= frm or to - frm > MAX_PUT_SPAN:
        raise _bad("to", "기간은 8일까지예요.")
    out = []
    for i, s in enumerate(shifts):
        a, b = _aware(s.starts_at, f"shifts.{i}.starts_at"), _aware(s.ends_at, f"shifts.{i}.ends_at")
        if a < frm or b > to:
            raise _bad(f"shifts.{i}", "근무 칸이 기간 밖에 있어요.")
        if not (MIN_SHIFT <= b - a <= MAX_SHIFT):
            raise _bad(f"shifts.{i}", "근무 칸은 15분에서 24시간 사이여야 해요.")
        if s.backup_user_id is not None and s.backup_user_id == s.user_id:
            raise _bad(f"shifts.{i}.backup_user_id", "예비 상생지원단원은 주 상생지원단과 다른 사람이어야 해요.")
        out.append((a, b, s.user_id, s.backup_user_id))
    out.sort(key=lambda x: x[0])
    for x, y in zip(out, out[1:], strict=False):
        if y[0] < x[1]:
            raise _bad("shifts", "근무 칸이 서로 겹쳐요.")
    return out


@router.put("/api/v1/duty/roster")
async def put_duty_roster(body: DutyRosterPut, request: Request, p: Principal = require_roles("ops")):
    _rate(p)
    frm, to = _aware(body.frm, "from"), _aware(body.to, "to")
    shifts = validate_shifts(frm, to, body.shifts)
    await ensure_visible(body.area_id)
    _check_area(p, body.area_id)
    people = {s[2] for s in shifts} | {s[3] for s in shifts if s[3] is not None}
    async with db.tx() as conn:
        if people:
            cur = await conn.execute(
                "select user_id from app.profiles where user_id = any(%s) and role = 'duty' and active and %s = any(area_ids)",
                (list(people), body.area_id),
            )
            ok = {r["user_id"] for r in await cur.fetchall()}
            if ok != people:
                raise _bad("shifts", "상생지원단 역할이 아니거나 이 상권을 맡지 않은 사람이 있어요.")
        await conn.execute("select pg_advisory_xact_lock(hashtext('dalbit_roster:' || %s))", (body.area_id,))
        cur = await conn.execute(
            "select starts_at, ends_at, user_id, backup_user_id from app.duty_roster where area_id = %s and starts_at >= %s and starts_at < %s order by starts_at",
            (body.area_id, frm, to),
        )
        before = await cur.fetchall()
        await conn.execute("delete from app.duty_roster where area_id = %s and starts_at >= %s and starts_at < %s", (body.area_id, frm, to))
        # 기간 앞에서 시작해 기간 안으로 들어오는 칸(남아 있는 칸)과 겹치면 안 된다
        cur = await conn.execute(
            "select starts_at, ends_at from app.duty_roster where area_id = %s and starts_at < %s and ends_at > %s", (body.area_id, to, frm)
        )
        for o in await cur.fetchall():
            if any(a < o["ends_at"] and b > o["starts_at"] for a, b, _, _ in shifts):
                raise _bad("shifts", "기간 앞에서 이어지는 근무 칸과 겹쳐요.")
        if shifts:
            async with conn.cursor() as c2:
                await c2.executemany(
                    "insert into app.duty_roster (area_id, starts_at, ends_at, user_id, backup_user_id) values (%s, %s, %s, %s, %s)",
                    [(body.area_id, a, b, u, bu) for a, b, u, bu in shifts],
                )
        detail = {"before": [[iso(x["starts_at"]), iso(x["ends_at"]), str(x["user_id"])] for x in before][:60]}
        await conn.execute(
            "insert into app.roster_changes (area_id, from_at, to_at, actor_id, reason, before_n, after_n, detail) values (%s, %s, %s, %s, 'put', %s, %s, %s::jsonb)",
            (body.area_id, frm, to, p.user_id, len(before), len(shifts), json.dumps(detail)),
        )
        out = await roster_body(conn, body.area_id, frm, to)
    return json_response(out, cache=PRIVATE_NO_STORE)
