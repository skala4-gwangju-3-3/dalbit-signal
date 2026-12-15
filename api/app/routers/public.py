"""공개 경로의 뼈대판. 계약: contracts/openapi.yaml (getPublicZone, createReport)."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import UTC

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from app.core import db

router = APIRouter()
QR_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")
PUBLIC_SHORT = "public, max-age=30, s-maxage=60, stale-while-revalidate=300"
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def error(status: int, code: str, message: str, request: Request) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": message, "request_id": getattr(request.state, "request_id", "")},
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/v1/public/zones/{qr_token}")
async def get_public_zone(qr_token: str, request: Request):
    """QR 토큰 → 구역 이름. DB 1쿼리."""
    if not QR_RE.match(qr_token):
        return error(404, "INVALID_QR", "QR 코드가 올바르지 않아요. 다시 찍어 주세요.", request)
    async with db.tx() as conn:
        cur = await conn.execute(
            "select z.id as zone_id, z.name as zone_name, a.id as area_id, a.name as area_name, z.accepting "
            "from app.zones z join app.areas a on a.id = z.area_id where z.qr_token = %s",
            (qr_token,),
        )
        row = await cur.fetchone()
    if row is None:
        return error(404, "INVALID_QR", "QR 코드가 올바르지 않아요. 다시 찍어 주세요.", request)
    return JSONResponse(row, headers={"Cache-Control": PUBLIC_SHORT})


@router.post("/api/v1/public/reports", status_code=201)
async def create_report_skeleton(request: Request, x_internal_secret: str | None = Header(default=None)):
    """0단계 쓰기 경로 측정용 뼈대. 실제 접수(P3)가 이 함수를 대체한다.

    - 사용자 글은 읽지도 저장하지도 않는다(고정 문구 '[측정]…'). is_test=true.
    - 공개 주소에서 아무나 쓰지 못하게 X-Internal-Secret 이 맞을 때만 저장한다(뼈대 한정, 계약과 다름).
    - 한 트랜잭션 3문: 구역 조회 → 접수 저장 → 이벤트 저장.
    """
    expected = os.environ.get("INTERNAL_CRON_SECRET", "")
    if not expected or not x_internal_secret or not hmac.compare_digest(x_internal_secret, expected):
        return error(404, "NOT_FOUND", "찾을 수 없어요.", request)
    body = await request.json()
    token = str(body.get("qr_token", ""))
    if not QR_RE.match(token):
        return error(404, "INVALID_QR", "QR 코드가 올바르지 않아요. 다시 찍어 주세요.", request)
    async with db.tx() as conn:
        cur = await conn.execute("select id, area_id, zone_no from app.zones z where qr_token = %s", (token,))
        z = await cur.fetchone()
        if z is None:
            return error(404, "INVALID_QR", "QR 코드가 올바르지 않아요. 다시 찍어 주세요.", request)
        prefix = {"seongsu-cafe": "SS", "kondae": "KD"}[z["area_id"]]
        code = f"{prefix}{z['zone_no']}-" + "".join(secrets.choice(CROCKFORD) for _ in range(4))
        cur = await conn.execute(
            "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency,"
            " ack_due_at, action_due_at, reply_due_at, is_test)"
            " select %s, %s, %s, %s, 'other', 'normal', 'other', 'normal', d.ack_due, d.action_due, d.reply_due, true"
            " from app.due_times(now(), 'normal') d returning id, created_at, reply_due_at",
            (code, z["id"], z["area_id"], "[측정] 0단계 뼈대 시험 접수"),
        )
        r = await cur.fetchone()
        await conn.execute(
            "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'received', 'resident', '{}')",
            (r["id"],),
        )
    secret = os.environ.get("STATUS_TOKEN_SECRET", "dev").encode()
    status_token = hmac.new(secret, code.encode(), hashlib.sha256).hexdigest()[:32]
    return JSONResponse(
        {
            "public_code": code,
            "status_token": status_token,
            "status_path": f"/s/{code}?t={status_token}",
            "reply_due_at": r["reply_due_at"].astimezone(UTC).isoformat(),
            "emergency_notice": False,
            "created_at": r["created_at"].astimezone(UTC).isoformat(),
        },
        status_code=201,
        headers={"Cache-Control": "no-store"},
    )
