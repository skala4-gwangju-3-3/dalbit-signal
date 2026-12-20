"""직원 인증·권한. 쿠키(dalbit_session, 암호화) 또는 Authorization: Bearer(Supabase access token).

JWT는 Supabase JWKS(ES256)로 검증하고, 역할·소속은 app.profiles에서 읽는다.
쿠키 인증의 변경 요청(POST 등)은 X-Requested-With: dalbit-web 헤더가 있어야 한다(CSRF).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Request

from app.core import db
from app.core.errors import ApiError

COOKIE_NAME = "dalbit_session"
COOKIE_MAX_AGE = 12 * 3600
SESSION_ABS_MAX_S = 24 * 3600  # 로그인한 뒤 갱신(refresh)을 아무리 해도 이 시간이 지나면 다시 로그인한다
GUEST_REQ_LIMIT = 1200  # 둘러보기: 같은 IP 에서 1분 요청 수(손님 id 는 매번 새로 받을 수 있어 id 기준 한도는 무의미)
CSRF_VALUE = "dalbit-web"


def csrf_ok(value: str) -> bool:
    """x-requested-with 값 비교. 비ASCII 는 str 끼리 compare_digest 가 TypeError(500)라 바이트로 비교한다."""
    return hmac.compare_digest(value.encode(), CSRF_VALUE.encode())

_jwk_client: jwt.PyJWKClient | None = None
_profile_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
PROFILE_TTL_S = 20.0


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    role: str  # merchant | duty | ops | gu
    display_name: str
    store_id: UUID | None = None
    area_ids: list[str] = field(default_factory=list)
    via: str = "bearer"  # bearer | cookie
    read_only: bool = False  # 심사용 둘러보기: 보기만, 바꾸는 요청은 모두 403


# ---- 쿠키 암호화 -------------------------------------------------------------
def _fernet() -> Fernet:
    secret = os.environ.get("SESSION_ENC_KEY", "")
    if not secret:
        raise ApiError(500, "INTERNAL")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def seal_session(access_token: str, refresh_token: str | None, started: int | None = None) -> str:
    """started: 처음 로그인한 시각(초). 토큰을 갱신해 다시 봉인해도 그대로 넘겨 절대 만료를 지킨다."""
    payload = json.dumps({"at": access_token, "rt": refresh_token, "t0": int(started if started is not None else time.time())}).encode()
    return _fernet().encrypt(payload).decode()


def seal_guest(guest_id: str, role: str = "ops", store_id: str | None = None) -> str:
    """심사용 둘러보기 쿠키. 비밀번호·Supabase 토큰 없이 서버 키로만 봉인한다(위조 불가).
    역할(role)·시연 가게(store)도 봉인 안에 넣는다. 클라이언트가 바꿀 수 없다."""
    body: dict[str, str] = {"guest": guest_id, "role": role}
    if store_id:
        body["store"] = store_id
    return _fernet().encrypt(json.dumps(body).encode()).decode()


GUEST_NAME = "둘러보기(보기 전용)"
READ_ONLY_MSG = "둘러보기는 보기만 할 수 있어요. 처리·회신 버튼은 직원 로그인 뒤 쓸 수 있어요."


# 둘러보기 역할: 보이는 상권. 가게는 시연 가게 한 곳(store_id)의 신고만 본다.
GUEST_ROLES = ("merchant", "duty", "ops", "gu")
GUEST_DUTY_AREAS = ("seongsu-cafe", "kondae")  # 시연 당번이 맡은 두 상권


def guest_principal(guest_id: str, role: str = "ops", store_id: str | None = None) -> Principal:
    from app.core.areas import AREA_ORDER

    if role not in GUEST_ROLES:
        raise ValueError(role)
    if role == "merchant" and not store_id:
        raise ValueError("store")  # 가게 둘러보기는 가게가 없으면 전체 신고가 보인다 → 만들지 않는다
    areas = list(GUEST_DUTY_AREAS) if role in ("merchant", "duty") else list(AREA_ORDER)
    return Principal(
        user_id=UUID(guest_id), role=role, display_name=GUEST_NAME,
        store_id=UUID(store_id) if role == "merchant" else None,
        area_ids=areas, via="cookie", read_only=True,
    )


def unseal_session(value: str) -> dict[str, Any] | None:
    try:
        return json.loads(_fernet().decrypt(value.encode(), ttl=COOKIE_MAX_AGE))
    except (InvalidToken, ValueError):
        return None


# ---- JWT ------------------------------------------------------------------
JWKS_LIFESPAN_S = 3600  # 받은 키 집합을 이만큼 쓴다. 지나면 다시 받아 폐기된 키가 빠진다
JWKS_MIN_INTERVAL_S = 30  # 모르는 kid 때문에 JWKS 를 다시 받는 일은 kid 와 상관없이 클라이언트 하나에서 이 간격보다 잦지 않다


def _jwks() -> jwt.PyJWKClient:
    """cache_keys=False: 키별 캐시(lru)는 만료가 없어 JWKS 에서 빠진(폐기된) 서명 키를 인스턴스가 사는 동안 계속 믿는다(L04).
    집합 캐시(1시간)만 쓰면 갱신 때 폐기된 kid 가 사라져 거절된다. 모르는 kid 의 강제 재요청은 PyJWT(2.15.1 고정)의
    cooldown_duration 이 전역 30초 간격으로 묶는다(L05). 부정 캐시(_bad_kids)는 같은 kid 반복만 막는다."""
    global _jwk_client
    if _jwk_client is None:
        url = os.environ["SUPABASE_URL"].rstrip("/") + "/auth/v1/.well-known/jwks.json"
        _jwk_client = jwt.PyJWKClient(url, cache_keys=False, lifespan=JWKS_LIFESPAN_S, timeout=5, cooldown_duration=JWKS_MIN_INTERVAL_S)
    return _jwk_client


# Supabase 토큰의 iat·nbf·exp 는 발급 서버 시계 기준이다. 우리 서버 시계가 몇 초만
# 늦어도 방금 받은 토큰이 '아직 유효하지 않음'(ImmatureSignatureError)으로 거부돼
# 로그인 직후 401 이 난다(12/17 로컬 시계 2초 늦음으로 실제 재현). 시계 오차만 허용한다.
JWT_LEEWAY_S = 30


def _verify_sync(token: str) -> dict[str, Any]:
    key = _jwks().get_signing_key_from_jwt(token)
    claims: dict[str, Any] = jwt.decode(
        token,
        key.key,
        algorithms=["ES256", "RS256"],
        audience="authenticated",
        options={"require": ["exp", "sub"]},
        leeway=JWT_LEEWAY_S,
    )
    # 발급자: Supabase 토큰은 늘 iss=<SUPABASE_URL>/auth/v1 을 싣는다. iss 가 있는데 다르면 거절(없는 토큰은 로컬 가짜 Auth 용으로 통과).
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    if base and "iss" in claims and claims["iss"] != f"{base}/auth/v1":
        raise jwt.InvalidIssuerError("Invalid issuer")
    return claims


_bad_kids: dict[str, float] = {}  # 모르는 kid → 다시 물어봐도 되는 시각(monotonic). 같은 가짜 kid 로 JWKS 를 계속 받으러 가지 않게
BAD_KID_TTL_S = 300.0


async def verify_jwt(token: str) -> dict[str, Any] | None:
    kid = None
    try:
        kid = jwt.get_unverified_header(token).get("kid")
    except jwt.PyJWTError:
        return None
    if kid and _bad_kids.get(str(kid), 0.0) > time.monotonic():
        return None
    try:
        return await asyncio.to_thread(_verify_sync, token)
    except jwt.ExpiredSignatureError:
        return None
    except jwt.PyJWKClientConnectionError:  # JWKS 를 못 받았다(일시 장애): 부정 캐시에 넣지 않는다
        return None
    except jwt.PyJWKClientError:  # 모르는 kid
        if kid:
            if len(_bad_kids) > 1000:
                _bad_kids.clear()
            _bad_kids[str(kid)] = time.monotonic() + BAD_KID_TTL_S
        return None
    except (jwt.PyJWTError, httpx.HTTPError, KeyError):
        return None


async def _refresh(rt: str) -> dict[str, Any] | None:
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY", "")
    if not base or not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post(f"{base}/auth/v1/token?grant_type=refresh_token", json={"refresh_token": rt}, headers={"apikey": key})
        if r.status_code == 200:
            return r.json()
    except httpx.HTTPError:
        return None
    return None


async def upstream_logout(access_token: str) -> bool:
    """Supabase 에 이 세션의 리프레시 토큰을 폐기하게 한다.

    scope=local: 이 기기 세션만(같은 계정을 쓰는 다른 기기는 유지). 실패해도 로그아웃은 계속한다."""
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY", "")
    if not base or not key or not access_token:
        return False
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post(f"{base}/auth/v1/logout?scope=local", headers={"apikey": key, "Authorization": f"Bearer {access_token}"})
        return r.status_code in (200, 204)
    except httpx.HTTPError:
        return False


async def load_profile(user_id: str) -> dict[str, Any] | None:
    now = time.monotonic()
    hit = _profile_cache.get(user_id)
    if hit and now - hit[0] < PROFILE_TTL_S:
        return hit[1]
    async with db.tx() as conn:
        cur = await conn.execute(
            "select p.user_id, p.role::text as role, p.store_id, p.display_name, p.area_ids, p.active "
            "from app.profiles p where p.user_id = %s",
            (user_id,),
        )
        row = await cur.fetchone()
    if row is not None and not row["active"]:
        row = None
    _profile_cache[user_id] = (now, row)
    return row


def forget_profile(user_id: str) -> None:
    _profile_cache.pop(user_id, None)


async def authenticate(request: Request) -> Principal:
    """401이면 ApiError. 같은 요청에서 두 번 부르면 캐시를 쓴다."""
    cached = getattr(request.state, "principal", None)
    if cached is not None:
        return cached  # type: ignore[no-any-return]
    token: str | None = None
    via = "bearer"
    refresh: str | None = None
    started: int | None = None
    authz = request.headers.get("authorization", "")
    if authz.lower().startswith("bearer "):
        token = authz[7:].strip()
    else:
        raw = request.cookies.get(COOKIE_NAME)
        if raw:
            sess = unseal_session(raw)
            if sess and sess.get("guest"):
                from app.core import appsettings  # 순환 import 피함

                # 스위치(features.guest_view)를 끄면 이미 나간 둘러보기 쿠키도 30초 안에 막힌다(남용을 보면 바로 닫을 수 있게)
                if ((await appsettings.get("features", {})) or {}).get("guest_view", True) is False:
                    raise ApiError(401, "UNAUTHENTICATED")
                return _guest_auth(request, str(sess["guest"]), str(sess.get("role") or "ops"), sess.get("store"))
            if sess:
                token, refresh, via = sess.get("at"), sess.get("rt"), "cookie"
                started = int(sess["t0"]) if isinstance(sess.get("t0"), int) else None
                if started is not None and time.time() - started > SESSION_ABS_MAX_S:
                    raise ApiError(401, "UNAUTHENTICATED")  # 절대 만료: 갱신으로 계속 늘릴 수 없다
    if not token:
        raise ApiError(401, "UNAUTHENTICATED")
    claims = await verify_jwt(token)
    if claims is None and via == "cookie" and refresh:
        fresh = await _refresh(refresh)
        if fresh and fresh.get("access_token"):
            claims = await verify_jwt(fresh["access_token"])
            if claims is not None:
                request.state.new_session = seal_session(fresh["access_token"], fresh.get("refresh_token") or refresh, started)
    if claims is None:
        raise ApiError(401, "UNAUTHENTICATED")
    if via == "cookie" and request.method not in ("GET", "HEAD", "OPTIONS"):
        if not csrf_ok(request.headers.get("x-requested-with", "")):
            raise ApiError(403, "FORBIDDEN", "요청 출처를 확인할 수 없어요.")
    prof = await load_profile(str(claims["sub"]))
    if prof is None:
        raise ApiError(401, "UNAUTHENTICATED")
    p = Principal(
        user_id=prof["user_id"],
        role=prof["role"],
        display_name=prof["display_name"],
        store_id=prof["store_id"],
        area_ids=list(prof["area_ids"] or []),
        via=via,
    )
    request.state.principal = p
    return p


GUEST_WRITE_ALLOWED = ("/api/v1/auth/logout", "/api/v1/auth/guest")


def _guest_auth(request: Request, guest_id: str, role: str = "ops", store_id: str | None = None) -> Principal:
    try:
        p = guest_principal(guest_id, role, store_id)
    except ValueError:
        raise ApiError(401, "UNAUTHENTICATED") from None
    from app.core.http import client_ip, key_hash  # 순환 import 피함
    from app.core.ratelimit import mem_hit, rl_headers

    ok, retry = mem_hit(f"guest:req:{key_hash(client_ip(request))}", GUEST_REQ_LIMIT, 60)  # 손님 id 가 아니라 IP 로 센다
    if not ok:
        raise ApiError(429, "RATE_LIMITED", retry_after_s=retry, headers=rl_headers(GUEST_REQ_LIMIT))
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if not csrf_ok(request.headers.get("x-requested-with", "")):
            raise ApiError(403, "FORBIDDEN", "요청 출처를 확인할 수 없어요.")
        if request.url.path not in GUEST_WRITE_ALLOWED:
            raise ApiError(403, "FORBIDDEN", READ_ONLY_MSG)
    request.state.principal = p
    return p


def require_roles(*roles: str, hide_as_404: bool = False):  # noqa: ANN201
    """FastAPI 의존성 팩토리. 역할이 아니면 403(숨김이면 404)."""

    async def dep(request: Request) -> Principal:
        try:
            p = await authenticate(request)
        except ApiError:
            if hide_as_404:
                raise ApiError(404, "NOT_FOUND") from None
            raise
        if p.role not in roles:
            raise ApiError(404, "NOT_FOUND") if hide_as_404 else ApiError(403, "FORBIDDEN")
        return p

    dep.__roles__ = roles  # type: ignore[attr-defined]  # scripts/check_contract.py 가 x-roles 와 대조한다
    return Depends(dep)


STAFF = ("merchant", "duty", "ops", "gu")
DUTY_OPS = ("duty", "ops")


async def require_internal(request: Request) -> None:
    """X-Internal-Secret(고정 시간 비교). 틀리면 401."""
    expected = os.environ.get("INTERNAL_CRON_SECRET", "")
    got = request.headers.get("x-internal-secret", "")
    if not expected or not got or not hmac.compare_digest(got.encode(), expected.encode()):
        raise ApiError(401, "UNAUTHENTICATED")


InternalOnly = Depends(require_internal)
require_internal.__internal__ = True  # type: ignore[attr-defined]
