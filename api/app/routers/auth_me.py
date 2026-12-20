"""직원 로그인·로그아웃·내 정보. 서버가 Supabase Auth에 대신 로그인하고 암호화 쿠키를 심는다."""
from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core import appsettings, auth, db
from app.core.areas import YAJANG_IDS, visible_ids
from app.core.auth import STAFF, Principal, require_roles
from app.core.errors import ApiError
from app.core.http import client_ip, iso, json_response, key_hash, no_content
from app.core.ratelimit import mem_hit, rl_headers
from app.routers.public import scale_poll

router = APIRouter()
LOGIN_LIMIT = 5  # 같은 이메일 10분 실패 한도
# 행사장처럼 여러 사람이 공인 IP 하나를 같이 쓰면, 남이 5번 틀린 것만으로 같은 IP의 다른 기기까지 잠긴다. 그래서 IP 키 한도는 따로 넓게 둔다.
LOGIN_IP_LIMIT = 50
LOGIN_WINDOW_S = 600


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)


async def build_me(p: Principal) -> dict[str, Any]:
    s = await appsettings.load_all()
    vis = await visible_ids()  # 스위치 꺼짐이면 새 6곳은 내 상권에서도 뺀다
    store_name = None
    if p.store_id:
        async with db.tx() as conn:
            cur = await conn.execute("select display_name from app.stores where id = %s", (p.store_id,))
            r = await cur.fetchone()
        store_name = r["display_name"] if r else None
    poll = s.get("poll") or {}
    return {
        "user_id": str(p.user_id),
        "role": p.role,
        "display_name": p.display_name,
        "store_id": str(p.store_id) if p.store_id else None,
        "store_name": store_name,
        "area_ids": [a for a in p.area_ids if a not in YAJANG_IDS or a in vis],
        "read_only": p.read_only,
        "demo_mode": bool((s.get("demo") or {}).get("enabled")),
        "night_rule_on": bool((s.get("night_rule") or {}).get("enabled")),
        "features": s.get("features") or {},
        "poll": scale_poll(poll, float(poll.get("scale", 1))),
        "server_time": iso(datetime.now(UTC)),
    }


@router.get("/api/v1/me")
async def get_me(request: Request, p: Principal = require_roles(*STAFF)):
    return json_response(await build_me(p), cache="private, no-store")


async def _refund_login(keys: list[str]) -> None:
    """미리 센 1회를 돌려준다(현재 창만, 0 아래로 안 내려간다). 성공은 키 둘 다, 상위 서비스 오류는 계정(이메일) 키만 넘긴다(아래 login 참고)."""
    async with db.tx() as conn:
        await conn.execute(
            "update app.rate_limits set count = greatest(count - 1, 0) where key = any(%s) and window_s = %s "
            "and window_start = to_timestamp(floor(extract(epoch from now()) / %s) * %s)",
            (keys, LOGIN_WINDOW_S, LOGIN_WINDOW_S, LOGIN_WINDOW_S),
        )



@router.post("/api/v1/auth/login")
async def login(body: LoginRequest, request: Request):
    k_ip, k_em = f"login:ip:{key_hash(client_ip(request))}", f"login:em:{key_hash(body.email.lower())}"
    keys = [k_ip, k_em]
    # 시도마다 먼저 DB에서 원자적으로 센다(app.rl_hit = insert … on conflict do update). 확인 뒤 증가하면
    # 동시 요청이 모두 한도 아래로 읽고 통과한다. 성공·상위 오류는 아래에서 되돌린다.
    # IP 를 먼저 센다: IP 한도로 막힌 시도는 이메일(계정) 키를 건드리지 않아야, 틀린 비밀번호 없이 계정이 잠기지 않는다(V1-02).
    blocked: tuple[int, int] | None = None
    async with db.tx() as conn:
        for k, lim in ((k_ip, LOGIN_IP_LIMIT), (k_em, LOGIN_LIMIT)):
            cur = await conn.execute("select allowed, retry_after_s from app.rl_hit(%s, %s, %s)", (k, LOGIN_WINDOW_S, lim))
            row = await cur.fetchone()
            if row is not None and not row["allowed"]:
                blocked = (lim, max(1, int(row["retry_after_s"])))
                break
    if blocked is not None:
        raise ApiError(429, "RATE_LIMITED", retry_after_s=blocked[1], headers=rl_headers(blocked[0]))
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    apikey = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY", "")
    if not base or not apikey:
        await _refund_login(keys)
        raise ApiError(503, "UPSTREAM_UNAVAILABLE")
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            resp = await c.post(f"{base}/auth/v1/token?grant_type=password", json={"email": body.email, "password": body.password}, headers={"apikey": apikey})
    except httpx.HTTPError:
        await _refund_login([k_em])  # 계정 잠금만 돌려준다. IP 한도는 남겨, 상위가 죽어 있어도 한 IP 의 시도가 끝없이 넘어가지 않게 한다
        raise ApiError(503, "UPSTREAM_UNAVAILABLE") from None
    if resp.status_code not in (200, 400, 401, 422):
        # 인증 서버의 5xx·429 등은 비밀번호 틀림이 아니다: 계정 잠금 횟수에 세지 않고 일시 오류로 안내한다. IP 키는 돌려주지 않는다(R1R-08)
        await _refund_login([k_em])
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "지금은 로그인 서버가 바빠요. 잠시 뒤에 다시 시도해 주세요.")
    tok = resp.json() if resp.status_code == 200 else None
    principal: Principal | None = None
    if tok and tok.get("access_token"):
        claims = await auth.verify_jwt(tok["access_token"])
        prof = await auth.load_profile(str(claims["sub"])) if claims else None
        if prof:
            principal = Principal(prof["user_id"], prof["role"], prof["display_name"], prof["store_id"], list(prof["area_ids"] or []), "cookie")
    if principal is None or tok is None:
        raise ApiError(401, "UNAUTHENTICATED", "이메일 또는 비밀번호가 올바르지 않아요.")  # 이미 센 시도가 실패로 남는다
    await _refund_login(keys)  # 성공은 실패 한도에 넣지 않는다
    resp_out = json_response(await build_me(principal), cache="no-store")
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp_out.set_cookie(
        auth.COOKIE_NAME, auth.seal_session(tok["access_token"], tok.get("refresh_token")),
        max_age=auth.COOKIE_MAX_AGE, httponly=True, secure=secure, samesite="lax", path="/",
    )
    return resp_out


class GuestLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["merchant", "duty", "ops", "gu"] = "ops"


GUEST_IP_LIMIT = 120  # 같은 IP 10분(행사장 한 와이파이 = 한 IP라 넉넉히)


@router.post("/api/v1/auth/guest")
async def guest_login(request: Request, body: GuestLoginRequest | None = None):
    """심사용 둘러보기. 대회 규칙 '시연 URL은 로그인 없이 바로 사용'에 맞춰 비밀번호 없이
    운영 상황판을 보기 전용으로 연다. 쿠키마다 다른 손님 id(속도 제한이 서로 안 섞이게),
    바꾸는 요청은 auth._guest_auth 가 전부 403. 끄려면 app.settings features.guest_view=false."""
    # 다른 사이트의 자동 제출 폼이 근무 중인 직원의 세션 쿠키를 둘러보기로 덮어쓰지 못하게(웹은 늘 이 머리줄을 보낸다)
    if request.headers.get("x-requested-with", "") != auth.CSRF_VALUE:
        raise ApiError(403, "FORBIDDEN", "요청 출처를 확인할 수 없어요.")
    s = await appsettings.load_all()
    if (s.get("features") or {}).get("guest_view", True) is False:
        raise ApiError(404, "NOT_FOUND")
    ok, retry = mem_hit(f"guest:ip:{key_hash(client_ip(request))}", GUEST_IP_LIMIT, LOGIN_WINDOW_S)
    if not ok:
        raise ApiError(429, "RATE_LIMITED", retry_after_s=retry, headers=rl_headers(GUEST_IP_LIMIT))
    role = body.role if body else "ops"
    store_id: str | None = None
    if role == "merchant":
        # 시연 가게 A: 성수 2구역의 활성 가게 중 이름순 첫 번째(운영 DB 기준 '성수 2구역 가게 A').
        async with db.tx() as conn:
            cur = await conn.execute("select id from app.stores where active and zone_id = 'SS-2' order by display_name, id limit 1")
            row = await cur.fetchone()
        if row is None:
            raise ApiError(404, "NOT_FOUND")
        store_id = str(row["id"])
    gid = str(uuid4())
    principal = auth.guest_principal(gid, role, store_id)
    resp_out = json_response(await build_me(principal), cache="no-store")
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp_out.set_cookie(
        auth.COOKIE_NAME, auth.seal_guest(gid, role, store_id),
        max_age=auth.COOKIE_MAX_AGE, httponly=True, secure=secure, samesite="lax", path="/",
    )
    return resp_out


@router.post("/api/v1/auth/logout")
async def logout(request: Request, p: Principal = require_roles(*STAFF)):
    # 쿠키만 지우면 복사본이 계속 쓰인다 → Supabase 쪽 세션(리프레시 토큰)도 폐기한다(실패해도 로그아웃은 진행).
    if not p.read_only:
        sealed = getattr(request.state, "new_session", None) or request.cookies.get(auth.COOKIE_NAME)  # 방금 갱신됐으면 새 토큰으로
        sess = auth.unseal_session(sealed) if sealed else None
        if sess and sess.get("at"):
            await auth.upstream_logout(str(sess["at"]))
    request.state.new_session = None  # 만료 토큰을 갱신하며 새 쿠키를 심었더라도 로그아웃 응답에서 다시 심지 않는다
    auth.forget_profile(str(p.user_id))
    resp = no_content()
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


_ = (Response, EmailStr)
