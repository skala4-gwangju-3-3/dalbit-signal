"""웹 푸시: 설정 조회, 직원 기기 등록·해제·시험, 민원인 신고 한 건 회신 알림 등록·해제. 계약: contracts/openapi.yaml."""
from __future__ import annotations

import re

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core import db
from app.core.auth import STAFF, Principal, require_roles
from app.core.errors import ApiError
from app.core.http import PUBLIC_SHORT, json_response, no_content
from app.core.ratelimit import enforce_db, mem_hit, rl_headers
from app.domain.push import service as push
from app.routers.public_reports import _check_code_token

router = APIRouter()
MAX_STAFF_DEVICES = 10
MAX_REPORT_DEVICES = 5


class PushKeys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class PushSubscriptionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(max_length=1000)
    keys: PushKeys
    open_path: str | None = Field(default=None, max_length=300)


class PushEndpointIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(max_length=1000)


def _check_sub(body: PushSubscriptionIn) -> None:
    if not push.endpoint_ok(body.endpoint):
        raise ApiError(422, "VALIDATION_FAILED", "알림을 받을 수 없는 주소예요.", fields=[{"field": "endpoint", "reason": "invalid_value"}])
    if not push.keys_ok(body.keys.p256dh, body.keys.auth):
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "keys", "reason": "invalid_value"}])


def _rate(p: Principal, scope: str, limit: int, window_s: int) -> None:
    ok, retry = mem_hit(f"{scope}:{p.user_id}", limit, window_s)
    if not ok:
        raise ApiError(429, "RATE_LIMITED", retry_after_s=retry, headers=rl_headers(limit))


@router.get("/api/v1/public/push/config")
async def get_push_config(request: Request):
    return json_response(await push.config(), cache=PUBLIC_SHORT)


@router.post("/api/v1/push/subscriptions")
async def add_push_subscription(body: PushSubscriptionIn, request: Request, p: Principal = require_roles(*STAFF)):
    _rate(p, "pushsub", 30, 600)
    _check_sub(body)
    async with db.tx() as conn:
        # 같은 endpoint 를 같은 사용자가 다시 등록하면 키만 갱신한다. 다른 직원이 이미 쓰는 endpoint 는 가로챌 수 없다(L36):
        # 기존 주인이 활성 계정이면 갱신하지 않고 409. 기기를 넘기려면 이전 계정이 로그아웃·알림 끄기로 구독을 먼저 지운다.
        # 직원 기기는 10대까지(오래된 것부터 지움).
        cur = await conn.execute(
            "insert into app.push_subscriptions (endpoint, p256dh, auth, user_id) values (%s, %s, %s, %s) "
            "on conflict (endpoint) where user_id is not null do update set p256dh = excluded.p256dh, auth = excluded.auth, "
            " user_id = excluded.user_id, fail_count = 0, created_at = now() "
            " where app.push_subscriptions.user_id = excluded.user_id "
            "    or not exists (select 1 from app.profiles pr where pr.user_id = app.push_subscriptions.user_id and pr.active)",
            (body.endpoint, body.keys.p256dh, body.keys.auth, p.user_id),
        )
        if cur.rowcount == 0:
            raise ApiError(409, "CONFLICT_STATE", "이 기기는 다른 계정에서 알림을 받고 있어요. 그 계정에서 알림을 끄거나 로그아웃한 뒤 다시 켜 주세요.")
        await conn.execute(
            "delete from app.push_subscriptions where user_id = %s and id not in "
            " (select id from app.push_subscriptions where user_id = %s order by created_at desc, id desc limit %s)",
            (p.user_id, p.user_id, MAX_STAFF_DEVICES),
        )
    return no_content()


@router.delete("/api/v1/push/subscriptions")
async def remove_push_subscription(body: PushEndpointIn, request: Request, p: Principal = require_roles(*STAFF)):
    _rate(p, "pushsub", 30, 600)
    async with db.tx() as conn:
        await conn.execute("delete from app.push_subscriptions where endpoint = %s and user_id = %s", (body.endpoint, p.user_id))
    return no_content()


@router.post("/api/v1/push/test")
async def send_test_push(request: Request, p: Principal = require_roles(*STAFF)):
    await enforce_db(request, "pushtest", 10, 600, ident=f"u:{p.user_id}")
    return json_response(await push.send_to_user(p.user_id, p.role))


def _open_path(public_code: str, t: str, open_path: str | None) -> str:
    """민원인 알림을 누르면 열 경로. /s/{code}?t={토큰} 만 허용(다른 주소로 보내는 피싱 막기)."""
    want = f"/s/{public_code}?t={t}"
    if open_path is None:
        return want
    if open_path != want and not re.fullmatch(re.escape(want) + r"(&[A-Za-z0-9_=%.-]{1,60})?", open_path):
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "open_path", "reason": "invalid_value"}])
    return open_path


@router.post("/api/v1/public/reports/{public_code}/push")
async def add_report_push(public_code: str, body: PushSubscriptionIn, request: Request, t: str | None = None):
    _check_code_token(public_code, t)
    await enforce_db(request, "rpush", 10, 600, per="device", fallback=public_code)
    assert t is not None
    _check_sub(body)
    path = _open_path(public_code, t, body.open_path)
    async with db.tx() as conn:
        cur = await conn.execute("select id from app.reports where public_code = %s and archived_at is null and not is_sandbox", (public_code,))
        r = await cur.fetchone()
        if r is None:
            raise ApiError(404, "NOT_FOUND")
        await conn.execute(
            "insert into app.push_subscriptions (endpoint, p256dh, auth, report_id, open_path) values (%s, %s, %s, %s, %s) "
            "on conflict (endpoint, report_id) where report_id is not null do update set p256dh = excluded.p256dh, auth = excluded.auth, "
            " open_path = excluded.open_path, fail_count = 0",
            (body.endpoint, body.keys.p256dh, body.keys.auth, r["id"], path),
        )
        await conn.execute(
            "delete from app.push_subscriptions where report_id = %s and id not in "
            " (select id from app.push_subscriptions where report_id = %s order by created_at desc, id desc limit %s)",
            (r["id"], r["id"], MAX_REPORT_DEVICES),
        )
    return no_content()


@router.delete("/api/v1/public/reports/{public_code}/push")
async def remove_report_push(public_code: str, body: PushEndpointIn, request: Request, t: str | None = None):
    _check_code_token(public_code, t)
    await enforce_db(request, "rpush", 10, 600, per="device", fallback=public_code)
    async with db.tx() as conn:
        cur = await conn.execute("select id from app.reports where public_code = %s and archived_at is null", (public_code,))
        r = await cur.fetchone()
        if r is None:
            raise ApiError(404, "NOT_FOUND")
        await conn.execute("delete from app.push_subscriptions where report_id = %s and endpoint = %s", (r["id"], body.endpoint))
    return no_content()
