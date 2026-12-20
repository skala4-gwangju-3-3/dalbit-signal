"""공개 경로: config, zones, data-sources. 계약: contracts/openapi.yaml."""
from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core import appsettings, db
from app.core.areas import visible_ids, yajang_on
from app.core.errors import ApiError
from app.core.http import PUBLIC_SHORT, device_cookie, iso, json_response, sign_did
from app.core.ratelimit import cookie_issue_allow, enforce_mem
from app.domain.demo import synthetic
from app.domain.mail import service as mail

router = APIRouter()
QR_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")
EXAMPLES = ["가게 앞 음악 소리가 너무 커요", "골목에 쓰레기가 쌓여 있어요", "입간판이 길을 막고 있어요"]


def scale_poll(poll: dict, scale: float) -> dict:
    keys = ("reporter_ms", "reporter_slow_ms", "staff_ms", "ops_ms", "signal_ms")
    return {k: int(poll[k] * max(scale, 1)) for k in keys}


_BANNER_COUNT = re.compile(r"가상 (?:신고|민원) \d+건")


def banner_text(banner: str | None, yajang: bool) -> str | None:
    """DB에 저장된 배너의 '가상 신고 N건'을 실제 가상 신고 수(synthetic.total_count)로 맞춘다. 숫자는 코드 상수에서만 온다."""
    return _BANNER_COUNT.sub(f"가상 민원 {synthetic.total_count(yajang)}건", banner, count=1) if banner else banner


@router.get("/api/v1/public/config")
async def get_public_config(request: Request):
    enforce_mem(request, "pub", 600, 600)
    s = await appsettings.load_all()
    demo = s.get("demo") or {}
    poll = s.get("poll") or {}
    features = dict(s.get("features") or {})
    if features.get("reply_email"):  # 서버가 실제로 보낼 수 있을 때만 화면에 이메일 칸을 보인다
        features["reply_email"] = await mail.enabled()
    body = {
        "features": features,
        "poll": scale_poll(poll, float(poll.get("scale", 1))),
        "emergency_numbers": ["112", "119"],
        "demo_banner": banner_text(demo.get("banner"), await yajang_on()) if demo.get("enabled") else None,
        "text_max": 500,
        "turnstile_site_key": None,
        "server_time": iso(datetime.now(UTC)),
    }
    return json_response(body, cache=PUBLIC_SHORT)


@router.get("/api/v1/public/zones/{qr_token}")
async def get_public_zone(qr_token: str, request: Request):
    """QR 토큰 → 구역 이름. 처음이면 기기 쿠키 dalbit_did를 심는다(그때는 캐시하지 않는다)."""
    enforce_mem(request, "zone", 600, 600)
    if not QR_RE.match(qr_token):
        raise ApiError(404, "INVALID_QR")
    shown = await visible_ids()  # 스위치 꺼짐이면 새 6곳 QR은 없는 QR과 같다
    async with db.tx() as conn:
        cur = await conn.execute(
            "select z.id as zone_id, z.name as zone_name, a.id as area_id, a.name as area_name, z.accepting "
            "from app.zones z join app.areas a on a.id = z.area_id where z.qr_token = %s and z.area_id = any(%s)",
            (qr_token, shown),
        )
        row = await cur.fetchone()
        # 새 기기 쿠키를 무제한으로 내주면 '쿠키를 받은 기기'로 접수해 쿠키 없는 접수의 IP 한도(newdev)를 피할 수 있다.
        # 같은 IP 10분 20대까지만 내주고(접수와 따로 센다), 넘으면 쿠키를 주지 않는다. 그 기기의 접수는 쿠키 없는 접수 한도(newdev)로 센다.
        issue = row is not None and not device_cookie(request) and await cookie_issue_allow(conn, request)
    if row is None:
        raise ApiError(404, "INVALID_QR")
    row["example_texts"] = EXAMPLES
    if device_cookie(request):
        return json_response(row, cache=PUBLIC_SHORT)
    resp = JSONResponse(row, headers={"Cache-Control": "private, no-store"})
    if not issue:
        return resp
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp.set_cookie("dalbit_did", sign_did(secrets.token_urlsafe(18)), max_age=365 * 86400, httponly=True, secure=secure, samesite="lax", path="/")
    return resp


AI_SERVICES = [
    {"name": "Jev jev-1.14.0 (TypeSafe)", "purpose": "민원 유형·긴급도 판정, 조작·욕설·개인정보 감지", "sends": "전화번호 등을 자동으로 가린 민원 글"},
    {"name": "gpt-6-luna (OpenAI)", "purpose": "외국어 민원 한국어 요약, 회신 초안 문장", "sends": "전화번호 등을 자동으로 가린 민원 글과 작성 언어. 회신 초안을 만들 때는 민원 유형과 조치 결과도 보냅니다. 회신은 사람이 승인합니다."},
]
STORED = [
    "전화번호 등을 자동으로 가린 민원 글",
    "민원 유형·긴급도, 처리 기록(열람·조치·회신 시각)",
    "AI 호출 횟수·비용·지연(내용 없음)",
    "서울시 실시간 자료에서 뽑은 값(혼잡 단계·예측·날씨)",
]
NOT_STORED = [
    "민원 원문(전화번호·주민번호·이메일·차량번호·계좌번호 가리기 전 글)",
    "민원인 이름과 연락처는 별도로 받지 않습니다. 민원 횟수 제한에는 IP 원본 대신 해시값을 씁니다.",
    "인허가 자료의 상호·전화번호",
    "서울시 실시간 응답 전체(뽑은 값만)",
]
# 회신 메일이 켜졌을 때만 바뀌는 안내(이메일은 연락처다 → '연락처는 받지 않습니다'를 그대로 두면 틀린 말이 된다)
MAIL_STORED = "회신 받을 이메일(적은 분만). 회신을 보내는 데만 쓰고 최종 회신 7일 뒤, 회신이 없어도 접수 30일 뒤 지웁니다."
MAIL_NOT_STORED = "민원인 이름과 전화번호는 받지 않습니다. 민원 횟수 제한에는 IP 원본 대신 해시값을 씁니다."


@router.get("/api/v1/public/data-sources")
async def get_data_sources(request: Request):
    enforce_mem(request, "pub", 600, 600)
    async with db.tx() as conn:
        cur = await conn.execute(
            "select d.id, d.name, d.provider, d.dataset_id, d.url, d.use, d.kind, "
            " coalesce(c.period_from, d.period_from) as period_from, coalesce(c.period_to, d.period_to) as period_to,"
            " coalesce(c.rows, d.rows)::int as rows, d.attribution "
            "from app.data_sources d left join app.v_data_coverage c on c.source_id = d.id order by d.sort_order, d.id"
        )
        rows = await cur.fetchall()
        cur = await conn.execute("select count(*)::int as n from app.reports where is_synthetic and archived_at is null")
        syn = (await cur.fetchone() or {"n": 0})["n"]
    mail_on = await mail.enabled()
    sources = []
    for r in rows:
        r["period_from"], r["period_to"] = iso(r["period_from"]), iso(r["period_to"])
        sources.append(r)
    body = {
        "sources": sources,
        "synthetic_report_count": syn,
        "ai_services": AI_SERVICES,
        "stored": [*STORED, MAIL_STORED] if mail_on else STORED,
        "not_stored": [MAIL_NOT_STORED if "연락처는 별도로" in x else x for x in NOT_STORED] if mail_on else NOT_STORED,
        "generated_at": iso(datetime.now(UTC)),
    }
    return json_response(body, cache=PUBLIC_SHORT)
