"""오류 형식(계약 Error). 내부 경로·SQL·스택은 응답에 넣지 않는다."""
from __future__ import annotations

import logging
from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("dalbit")

DEFAULT_MESSAGES = {
    "VALIDATION_FAILED": "입력을 확인해 주세요.",
    "INVALID_QR": "QR 코드가 올바르지 않아요. 다시 찍어 주세요.",
    "NOT_FOUND": "찾을 수 없어요.",
    "UNAUTHENTICATED": "로그인이 필요해요.",
    "FORBIDDEN": "이 작업을 할 권한이 없어요.",
    "CONFLICT_STATE": "지금 상태에서는 할 수 없는 작업이에요.",
    "ALREADY_DONE": "이미 처리된 작업이에요.",
    "IDEMPOTENCY_MISMATCH": "같은 요청 키로 다른 내용을 보낼 수 없어요.",
    "RATE_LIMITED": "요청이 너무 많아요. 잠시 뒤 다시 시도해 주세요.",
    "REPLY_REJECTED": "회신 문구에 보낼 수 없는 내용이 있어요.",
    "UPSTREAM_UNAVAILABLE": "외부 서비스가 잠시 응답하지 않아요.",
    "INTERNAL": "일시적인 오류가 났어요. 잠시 뒤 다시 시도해 주세요.",
}


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str | None = None,
        *,
        fields: list[dict[str, str]] | None = None,
        retry_after_s: int | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message or DEFAULT_MESSAGES.get(code, "오류가 났어요.")
        self.fields = fields
        self.retry_after_s = retry_after_s
        self.headers = headers or {}


def error_body(request: Request, code: str, message: str, fields=None, retry_after_s=None) -> dict[str, Any]:
    body: dict[str, Any] = {"code": code, "message": message, "request_id": getattr(request.state, "request_id", "")}
    if retry_after_s is not None:
        body["retry_after_s"] = retry_after_s
    if fields:
        body["fields"] = fields
    return body


def error_response(request: Request, exc: ApiError) -> JSONResponse:
    headers = {"Cache-Control": "no-store", **exc.headers}
    if exc.retry_after_s is not None:
        headers.setdefault("Retry-After", str(exc.retry_after_s))
    return JSONResponse(error_body(request, exc.code, exc.message, exc.fields, exc.retry_after_s), status_code=exc.status, headers=headers)


_REASON_MAP = {"missing": "required", "string_too_short": "too_short", "string_too_long": "too_long"}


def _field_reason(err: dict[str, Any]) -> str:
    t = err.get("type", "")
    if t in _REASON_MAP:
        return _REASON_MAP[t]
    if t == "value_error" and "empty" in str(err.get("msg", "")):
        return "empty"
    return "invalid_value"


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):  # noqa: ANN202
        return error_response(request, exc)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):  # noqa: ANN202
        if any(er.get("loc", ("",))[0] == "path" for er in exc.errors()):  # 잘못된 번호는 없는 번호와 같은 404
            return error_response(request, ApiError(404, "NOT_FOUND"))
        fields = []
        for e in exc.errors()[:10]:
            loc = [str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path", "header", "cookie")]
            fields.append({"field": ".".join(loc) or "body", "reason": _field_reason(e)})
        return error_response(request, ApiError(422, "VALIDATION_FAILED", fields=fields))

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):  # noqa: ANN202
        if exc.status_code == 400:  # 본문 해석 실패 등 → 입력 오류로 통일
            return error_response(request, ApiError(422, "VALIDATION_FAILED"))
        if exc.status_code == 404:
            return error_response(request, ApiError(404, "NOT_FOUND"))
        if exc.status_code == 405:
            return error_response(request, ApiError(405, "NOT_FOUND", "지원하지 않는 요청이에요.", headers=dict(exc.headers or {})))
        return error_response(request, ApiError(exc.status_code, "INTERNAL"))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):  # noqa: ANN202
        # 본문·토큰·SQL 은 남기지 않는다: 예외 종류·SQLSTATE·요청 ID·경로만.
        sqlstate = getattr(exc, "sqlstate", None) or "-"
        rid = getattr(request.state, "request_id", "")
        log.error("unhandled %s sqlstate=%s rid=%s path=%s", type(exc).__name__, sqlstate, rid, request.url.path)
        # 풀 대기 초과·연결 끊김·교착(40P01)·직렬화 실패(40001)는 잠시 뒤 다시 하면 되는 오류
        if isinstance(exc, (PoolTimeout, psycopg.OperationalError)):
            return error_response(request, ApiError(503, "UPSTREAM_UNAVAILABLE", retry_after_s=2))
        return error_response(request, ApiError(500, "INTERNAL"))
