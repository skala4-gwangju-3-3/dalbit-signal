"""내 알림. 대상: 내 역할 · 내 가게 · 나."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request

from app.core import db
from app.core.auth import STAFF, Principal, require_roles
from app.core.errors import ApiError
from app.core.http import PRIVATE_NO_STORE, iso, json_response, no_content

router = APIRouter()


def _target(p: Principal) -> tuple[str, list[Any]]:
    if p.role == "merchant":
        return "(n.target_store_id = %s or n.target_user_id = %s)", [p.store_id, p.user_id]
    # 당번 교대·빈 시간 알림(신고 없음)은 맡은 상권 것만
    return "(n.target_role = %s or n.target_user_id = %s) and (n.report_id is not null or n.area_id is null or n.area_id = any(%s))", [p.role, p.user_id, list(p.area_ids or [])]


@router.get("/api/v1/notifications")
async def list_notifications(request: Request, since: datetime | None = None, p: Principal = require_roles(*STAFF)):
    tsql, tp = _target(p)
    if p.role in ("duty", "gu"):  # 신고 알림도 맡은 상권 것만(다른 상권 신고의 id·접수번호가 새지 않게)
        tsql += " and (r.id is null or r.area_id = any(%s::text[]))"
        tp = [*tp, list(p.area_ids or [])]
    base = (
        " from app.notifications n left join app.reports r on r.id = n.report_id left join app.zones z on z.id = r.zone_id"
        f" where n.voided_at is null and {tsql} and n.created_at > now() - interval '3 days'"
        " and (r.id is null or (r.archived_at is null and not r.is_sandbox and not r.is_test and r.status <> 'hidden'))"
    )
    async with db.tx() as conn:
        sql = (
            "select n.id, n.kind, n.report_id, r.public_code, z.name as zone_name, coalesce(n.area_id, r.area_id) as area_id,"
            " n.count, n.starts_at, n.created_at, n.read_at" + base
        )
        params = list(tp)
        if since is not None:
            sql += " and n.created_at > %s"
            params.append(since)
        cur = await conn.execute(sql + " order by n.id desc limit 100", params)
        rows = await cur.fetchall()
        cur = await conn.execute("select count(*)::int as c" + base + " and n.read_at is null", tp)
        unread = (await cur.fetchone() or {"c": 0})["c"]
    items = [
        {"id": int(n["id"]), "kind": n["kind"], "report_id": str(n["report_id"]) if n["report_id"] else None, "public_code": n["public_code"],
         "zone_name": n["zone_name"], "area_id": n["area_id"], "count": n["count"], "starts_at": iso(n["starts_at"]),
         "created_at": iso(n["created_at"]), "read_at": iso(n["read_at"])}
        for n in rows
    ]
    return json_response({"items": items, "unread": unread, "server_time": iso(datetime.now(UTC))}, cache=PRIVATE_NO_STORE)


@router.post("/api/v1/notifications/{nid}/read")
async def read_notification(nid: int, request: Request, p: Principal = require_roles(*STAFF)):
    tsql, tp = _target(p)
    if p.role in ("duty", "gu"):  # 목록과 같은 범위: 다른 상권 신고의 알림은 id 를 알아도 읽음 처리하지 못한다(L19)
        tsql += " and (n.report_id is null or exists (select 1 from app.reports r where r.id = n.report_id and r.area_id = any(%s::text[])))"
        tp = [*tp, list(p.area_ids or [])]
    async with db.tx() as conn:
        cur = await conn.execute(
            f"update app.notifications n set read_at = coalesce(read_at, now()) where n.id = %s and n.voided_at is null and {tsql} returning n.id",
            [nid, *tp],
        )
        row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    return no_content()
