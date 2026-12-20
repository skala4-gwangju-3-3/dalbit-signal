"""요청 도우미: 클라이언트 IP, 해시, 시각 문자열, 응답 만들기."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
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


def _on_vercel() -> bool:
    return any(os.environ.get(k) for k in ("VERCEL", "VERCEL_ENV"))


def _secret(name: str) -> bytes:
    """HMAC 비밀. 비어 있으면 로컬·시험에서만 공개 상수로 대신하고, 그 밖(prod·preview)에서는 막는다(실패는 닫힌다).

    APP_ENV 가 비어 있어도 Vercel 안(VERCEL·VERCEL_ENV)이면 로컬로 보지 않고 막는다(M1). 로컬 개발(APP_ENV·VERCEL 모두 없음)은 그대로다."""
    v = os.environ.get(name)
    if v:
        return v.encode()
    app_env = os.environ.get("APP_ENV")
    if app_env is None:  # 아예 없음: 로컬 개발이면 공개 상수, Vercel 안이면 막는다
        if not _on_vercel():
            return ("dev-" + name).encode()
    elif app_env in _DEV_FALLBACK_ENVS:
        return ("dev-" + name).encode()
    raise RuntimeError(f"{name} 가 비어 있다")


def hmac_hex(secret_name: str, value: str, n: int = 32) -> str:
    return hmac.new(_secret(secret_name), value.encode(), hashlib.sha256).hexdigest()[:n]


def device_hash(did: str) -> bytes:
    return hmac.new(_secret("DEVICE_HASH_SECRET"), did.encode(), hashlib.sha256).digest()


def idem_hash(qr_token: str, lang: str, masked_text: str) -> bytes:
    """Idempotency-Key 재전송 판별용 본문 해시(D-04). 가리기 전 원문이 아니라 가린 글로, 서버 비밀 HMAC 으로 만든다.
    소금 없는 SHA-256(원문)이면 DB 를 읽는 사람이 전화번호 숫자를 대입해 되찾을 수 있다.
    새 환경 변수 없이 기존 DEVICE_HASH_SECRET 을 쓰고 'idem:' 접두로 용도를 나눈다."""
    return hmac.new(_secret("DEVICE_HASH_SECRET"), f"idem:{qr_token}|{lang}|{masked_text}".encode(), hashlib.sha256).digest()


_DID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
DID_COOKIE = "dalbit_did"


def sign_did(did: str) -> str:
    """기기 쿠키 값 '<id>.<서명 16자>'. 서명은 서버 비밀로 만든 HMAC(L07)."""
    return f"{did}.{hmac_hex('DEVICE_HASH_SECRET', 'did-cookie:' + did, 16)}"


def device_cookie(request: Request) -> str | None:
    """요청의 기기 쿠키에서 서명이 맞는 기기 id 만 돌려준다. 없거나 서명이 틀리면(위조·예전 서명 없는 값) None = 쿠키 없음으로 본다."""
    raw = request.cookies.get(DID_COOKIE)
    if not raw or len(raw) > 100:
        return None
    did, _, sig = raw.rpartition(".")
    # 비ASCII 서명은 str 끼리 compare_digest 가 TypeError(500)라 바이트로 비교한다
    if not _DID_RE.fullmatch(did) or not sig.isascii() or not hmac.compare_digest(sign_did(did).rpartition(".")[2].encode(), sig.encode()):
        return None
    return did


def key_hash(value: str) -> str:
    """속도 제한 키용 짧은 해시(원본 IP·이메일을 저장하지 않는다)."""
    return hmac.new(_secret("DEVICE_HASH_SECRET"), value.encode(), hashlib.sha256).hexdigest()[:20]


def status_token(public_code: str) -> str:
    return hmac_hex("STATUS_TOKEN_SECRET", public_code, 32)


def token_ok(public_code: str, t: str) -> bool:
    return t.isascii() and hmac.compare_digest(status_token(public_code).encode(), t.encode())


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
TEAM_EXP_MAX_DIGITS = 12  # 만료 시각(초)은 10자리. 넉넉히 12자리까지만 읽는다


def sign_team_cookie(label: str = "team") -> str:
    exp = int(time.time()) + TEAM_MAX_AGE
    sig = hmac_hex("TEAM_DEVICE_SIGNING_SECRET", f"team.{exp}", 32)
    return f"{exp}.{sig}"


def team_cookie_ok(value: str | None) -> bool:
    if not value or "." not in value:
        return False
    exp_s, _, sig = value.partition(".")
    # '²' 같은 글자는 isdigit 이 참인데 int() 는 ValueError. 4,300자리가 넘는 숫자도 ValueError(파이썬 3.12 기본 상한)
    # → 길이를 먼저 막는다(지금 시각은 10자리)
    if len(exp_s) > TEAM_EXP_MAX_DIGITS or not (exp_s.isascii() and exp_s.isdigit()) or int(exp_s) < time.time():
        return False
    return sig.isascii() and hmac.compare_digest(hmac_hex("TEAM_DEVICE_SIGNING_SECRET", f"team.{exp_s}", 32).encode(), sig.encode())
