"""요청 도우미: 클라이언트 IP, 해시, 시각 문자열, 응답 만들기."""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from datetime import UTC, date, datetime
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, Response

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
PUBLIC_SHORT = "public, max-age=30, s-maxage=60, stale-while-revalidate=300"
PRIVATE_SHORT = "private, max-age=30"
PRIVATE_NO_STORE = "private, no-store"
NO_STORE = "no-store"


def _trust_forwarded() -> bool:
    """Vercel 안(환경 변수 VERCEL)이거나 TRUST_PROXY_HEADERS=1 일 때만 전달 헤더를 믿는다."""
    on_vercel = any(os.environ.get(k) for k in ("VERCEL", "VERCEL_ENV", "VERCEL_REGION"))
    return on_vercel or os.environ.get("TRUST_PROXY_HEADERS", "").strip().lower() in ("1", "true", "yes", "on")


def client_ip(request: Request) -> str:
    """속도 제한 키로 쓰는 클라이언트 IP.

    Vercel 은 들어오는 X-Forwarded-For 를 덮어써서(외부 값을 넘기지 않는다) 위조를 막고,
    x-vercel-forwarded-for·x-real-ip 도 같은 값을 준다(https://vercel.com/docs/headers/request-headers).
    그래서 Vercel 안에서는 x-vercel-forwarded-for → x-real-ip 순으로 읽는다.
    X-Forwarded-For 맨 앞 값은 클라이언트가 정할 수 있어 쓰지 않는다.
    그 밖의 환경(로컬·다른 호스팅)은 헤더를 무시하고 소켓 주소를 쓴다.
    """
    if _trust_forwarded():
        for name in ("x-vercel-forwarded-for", "x-real-ip"):
            v = request.headers.get(name, "").split(",")[0].strip()
            if v:
                return v
    client = getattr(request, "client", None)
    return client.host if client else "0.0.0.0"


_DEV_FALLBACK_ENVS = {"local", "test", "ci", "loadtest"}


def _secret(name: str) -> bytes:
    """HMAC 비밀. 비어 있으면 로컬·시험에서만 공개 상수로 대신하고, 그 밖(prod·preview)에서는 막는다(실패는 닫힌다)."""
    v = os.environ.get(name)
    if v:
        return v.encode()
    if os.environ.get("APP_ENV", "local") in _DEV_FALLBACK_ENVS:
        return ("dev-" + name).encode()
    raise RuntimeError(f"{name} 가 비어 있다")


def hmac_hex(secret_name: str, value: str, n: int = 32) -> str:
    return hmac.new(_secret(secret_name), value.encode(), hashlib.sha256).hexdigest()[:n]


def device_hash(did: str) -> bytes:
    return hmac.new(_secret("DEVICE_HASH_SECRET"), did.encode(), hashlib.sha256).digest()


def key_hash(value: str) -> str:
    """속도 제한 키용 짧은 해시(원본 IP·이메일을 저장하지 않는다)."""
    return hmac.new(_secret("DEVICE_HASH_SECRET"), value.encode(), hashlib.sha256).hexdigest()[:20]


def status_token(public_code: str) -> str:
    return hmac_hex("STATUS_TOKEN_SECRET", public_code, 32)


def token_ok(public_code: str, t: str) -> bool:
    return hmac.compare_digest(status_token(public_code), t)


def iso(v: datetime | date | None) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return v.isoformat()


def now_iso() -> str:
    return iso(datetime.now(UTC)) or ""


def json_response(body: Any, status: int = 200, cache: str = NO_STORE, headers: dict[str, str] | None = None) -> JSONResponse:
    h = {"Cache-Control": cache}
    if headers:
        h.update(headers)
    return JSONResponse(body, status_code=status, headers=h)


def no_content(cache: str = NO_STORE) -> Response:
    return Response(status_code=204, headers={"Cache-Control": cache})


# ---- 팀 기기 서명 쿠키(속도 제한 제외) ---------------------------------------
TEAM_COOKIE = "dalbit_team"
TEAM_MAX_AGE = 7 * 86400


def sign_team_cookie(label: str = "team") -> str:
    exp = int(time.time()) + TEAM_MAX_AGE
    sig = hmac_hex("TEAM_DEVICE_SIGNING_SECRET", f"team.{exp}", 32)
    return f"{exp}.{sig}"


def team_cookie_ok(value: str | None) -> bool:
    if not value or "." not in value:
        return False
    exp_s, _, sig = value.partition(".")
    if not exp_s.isdigit() or int(exp_s) < time.time():
        return False
    return hmac.compare_digest(hmac_hex("TEAM_DEVICE_SIGNING_SECRET", f"team.{exp_s}", 32), sig)
