"""보안 헤더. API 응답에 붙인다(SPEC 9-2). CORS는 열지 않는다(같은 주소)."""
from fastapi import Request, Response

_BASE = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
}


def apply_headers(request: Request, response: Response) -> None:
    for k, v in _BASE.items():
        response.headers.setdefault(k, v)
    new_session = getattr(request.state, "new_session", None)
    if new_session:
        from app.core.auth import COOKIE_MAX_AGE, COOKIE_NAME

        response.set_cookie(COOKIE_NAME, new_session, max_age=COOKIE_MAX_AGE, httponly=True, secure=True, samesite="lax", path="/")
