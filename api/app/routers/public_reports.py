"""민원인 신고 흐름: 접수 · AI 분류 시작 · 내 신고 · 만족도. 계약: contracts/openapi.yaml."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core import appsettings, db, ratelimit
from app.core.areas import visible_ids
from app.core.errors import ApiError
from app.core.http import (
    CROCKFORD,
    client_ip,
    device_cookie,
    device_hash,
    idem_hash,
    iso,
    json_response,
    key_hash,
    no_content,
    sign_did,
    status_token,
    token_ok,
)
from app.core.ratelimit import enforce_db, enforce_mem, report_limits, rl_headers
from app.domain.ai.intake import detect_emergency, mask_pii_regex, normalize, rule_classify
from app.domain.mail import service as mail
from app.domain.push import service as push

log = logging.getLogger("dalbit.reports")
router = APIRouter()

QR_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")
CODE_RE = re.compile(r"^(SS|KD|SD|GR|CD|KM|SO|SM|SR|CS|SB)[1-9]-[0-9A-HJKMNP-TV-Z]{4}$")  # 0092: 기준 5곳 + 달빛야장 6곳(KM SO SM SR CS SB) 접두어(app.reports 제약과 같음)
TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
REPLAY_PER_MIN = 30  # 같은 키·같은 본문 재전송 전용 한도(IP 당 분당). 정상 재시도(몇 번)는 넉넉히 통과하고, 같은 요청을 퍼붓는 것만 끊는다(R1R-11)


class CreateReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    qr_token: str = Field(max_length=64)
    text: str = Field(min_length=1, max_length=500)
    lang: Literal["ko", "en", "zh", "ja"]
    turnstile_token: str | None = Field(default=None, max_length=2048)
    reply_email: str | None = Field(default=None, max_length=254)  # 회신 받을 이메일(선택). 로그·AI 호출에 넣지 않는다
    reply_email_consent: bool | None = None


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    score: int = Field(ge=1, le=5)


INSERT_SQL = """
with z as (
  select z.id, z.area_id, z.zone_no, a.code_prefix, z.geom, z.accepting
    from app.zones z join app.areas a on a.id = z.area_id where z.qr_token = %(qr)s and z.area_id = any(%(shown)s)),
st as (
  select coalesce(array_agg(x.id order by x.d), '{}'::uuid[]) as ids from (
    select s.id, extensions.st_distance(s.geom::extensions.geography, extensions.st_centroid(z.geom)::extensions.geography) as d
      from app.stores s, z where s.zone_id = z.id and s.active order by d limit 3) x),
dt as (select * from app.due_times(now(), %(urg)s::app.urgency)),
ins as (
  insert into app.reports (public_code, zone_id, area_id, lang, text_masked, category, urgency, rule_category, rule_urgency,
                           ai_source, status, store_ids, emergency_notice, ack_due_at, action_due_at, reply_due_at,
                           device_hash, idempotency_key, idem_body_hash, is_test)
  select z.code_prefix || z.zone_no::text || '-' || %(suffix)s, z.id, z.area_id, %(lang)s, %(text)s,
         %(cat)s::app.category, %(urg)s::app.urgency, %(cat)s::app.category, %(urg)s::app.urgency, 'rule',
         (case when cardinality(st.ids) > 0 then 'assigned' else 'received' end)::app.report_status,
         st.ids, %(emerg)s, dt.ack_due, dt.action_due, dt.reply_due, %(dh)s, %(idem)s, %(bh)s, %(is_test)s
    from z, st, dt where z.accepting
  returning id, public_code, created_at, reply_due_at, store_ids, emergency_notice),
ev as (
  insert into app.report_events (report_id, type, actor_role, detail)
  select id, 'received', 'resident', '{}'::jsonb from ins
  union all select id, 'rule_classified', 'system', jsonb_build_object('category', %(cat)s::text, 'urgency', %(urg)s::text) from ins
  union all select id, 'assigned', 'system', jsonb_build_object('stores', cardinality(store_ids)) from ins where cardinality(store_ids) > 0
  returning 1),
nt as (
  insert into app.notifications (report_id, kind, target_role, target_store_id)
  select ins.id, 'new_report', null, sid from ins, unnest(ins.store_ids) as sid
  union all select ins.id, 'new_report', 'duty', null from ins
  union all select ins.id, 'new_report', 'ops', null from ins
  on conflict do nothing returning 1)
select ins.*, (select count(*) from ev) as n_events from ins
"""


def _qa_test_call(request: Request, masked: str) -> bool:
    """시험 신고 표식(is_test)은 X-Internal-Secret 이 맞는 호출이 글 머리말 [QA시험]을 달았을 때만 켠다. 글 머리말만으로는 켜지지 않는다(시민이 푸시·목록을 막는 데 못 쓰게)."""
    expected = os.environ.get("INTERNAL_CRON_SECRET", "")
    got = request.headers.get("x-internal-secret", "")
    return bool(expected and got and masked.startswith("[QA시험]") and hmac.compare_digest(got.encode(), expected.encode()))


def _suffix() -> str:
    return "".join(secrets.choice(CROCKFORD) for _ in range(4))


def _create_body(public_code: str, created_at: datetime, reply_due_at: datetime, emergency: bool, reply_mail: bool = False) -> dict[str, Any]:
    tok = status_token(public_code)
    out = {
        "public_code": public_code,
        "status_token": tok,
        "status_path": f"/s/{public_code}?t={tok}",
        "reply_due_at": iso(reply_due_at),
        "emergency_notice": emergency,
        "created_at": iso(created_at),
    }
    if reply_mail:  # 이메일을 저장했을 때만(회신 메일이 꺼져 있으면 응답은 예전과 같다)
        out["reply_mail"] = True
    return out


@router.post("/api/v1/public/reports")
async def create_report(
    request: Request,
    body: CreateReportRequest,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
):
    if not QR_RE.match(body.qr_token):
        raise ApiError(404, "INVALID_QR")
    text = normalize(body.text)
    if not text:
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "text", "reason": "empty"}])
    masked, _kinds = mask_pii_regex(text)
    body_hash = idem_hash(body.qr_token, body.lang, masked)  # 가린 글 기준 + 서버 비밀 HMAC(D-04). 원문 해시는 남기지 않는다
    masked = masked[:500]
    emergency = detect_emergency(text)
    rule = rule_classify(masked)
    did = device_cookie(request)  # 서명이 틀린 쿠키는 없는 것으로 본다 → 아래에서 새 기기로 취급(newdev IP 한도)
    # 기기 쿠키가 없으면 여기서 만든다. 구역 조회(GET zones)는 CDN이 캐시하므로(public, s-maxage) 캐시 적중 응답에는
    # Set-Cookie가 없다 → 새 기기가 쿠키 없이 접수까지 오면 기기 한도가 빠진다(운영 실측). 첫 접수부터 센다.
    new_did = None if did else secrets.token_urlsafe(18)
    did = did or new_did
    dh = device_hash(did) if did else None
    limits, _profile = await report_limits(request, did)
    if new_did and limits:
        # 쿠키 없이 보내면 요청마다 '새 기기'라 기기 한도가 비어 버린다(S-04). 쿠키 없는 요청만 따로 IP 기준으로 더 좁게 센다.
        limits.append((ratelimit.newdev_key(request), 600, ratelimit.NEW_DEVICE_IP_10M))
    # 회신 메일(스위치가 꺼져 있으면 보낸 이메일을 버린다 → 예전 흐름 그대로). 주소는 별도 표에만 저장한다.
    email: str | None = None
    if body.reply_email and body.reply_email.strip() and await mail.enabled():
        email = mail.clean_email(body.reply_email)
        if email is None:
            raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "reply_email", "reason": "invalid_value"}])
        if body.reply_email_consent is not True:
            raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "reply_email_consent", "reason": "required"}])
    # 메일 한도(팀 기기는 없음): 같은 이메일 하루 5건, 같은 IP 한 시간 60건. 주소·IP 대신 해시로 센다.
    # 넘으면 민원은 그대로 받고 메일만 보내지 않는다(남이 그 주소로 먼저 채워도 진짜 민원이 막히지 않게).
    mail_limits = (
        [(f"mail:{key_hash(_mail_cap_addr(email))}", 86400, mail.EMAIL_DAILY_LIMIT), (f"mailip:{key_hash(client_ip(request))}", 3600, mail.EMAIL_IP_HOURLY_LIMIT)]
        if email and limits else []
    )

    async def mail_ok(conn: Any) -> bool:
        """민원이 실제로 접수된 뒤에만 센다(잘못된 QR·한도에 걸린 요청으로 남의 주소 한도를 채우지 못하게)."""
        if not mail_limits:
            return True
        cur = await conn.execute(
            "select coalesce(bool_and(r.allowed), true) as ok from (values (%s,%s,%s),(%s,%s,%s)) as v(k, w, l),"
            " lateral app.rl_hit(v.k, v.w::int, v.l::int) as r",
            [x for lim in mail_limits for x in lim],
        )
        return bool((await cur.fetchone())["ok"])

    shown = await visible_ids()  # 스위치 꺼짐이면 새 6곳 QR로는 접수하지 않는다(없는 QR과 같은 404)
    blocked_retry: int | None = None
    blocked_limit = 0
    row: dict[str, Any] | None = None
    replay: dict[str, Any] | None = None
    for _attempt in range(3):
        try:
            async with db.tx() as conn:
                # 이미 저장된 접수의 같은 키·같은 본문 재전송은 한도를 쓰지 않는다(A-18). 키와 본문이 모두 맞아야 하므로 새 접수의 한도는 약해지지 않는다.
                limited = bool(limits)
                if limits:
                    cur = await conn.execute("select idem_body_hash from app.reports where idempotency_key = %s", (idempotency_key,))
                    prior = await cur.fetchone()
                    limited = not (prior is not None and bytes(prior["idem_body_hash"] or b"") == body_hash)
                    if not limited:  # 재전송 전용 느슨한 한도(IP 당 분당 30회). 새 접수 한도(DB)는 쓰지 않는다 → 정상 재시도는 막지 않고, 같은 요청 반복만 끊는다
                        ratelimit.enforce_mem(request, "replay", REPLAY_PER_MIN, 60)
                if limited:
                    ph = ",".join(["(%s,%s,%s)"] * len(limits))
                    params: list[Any] = [x for lim in limits for x in lim]
                    cur = await conn.execute(
                        f"select v.l::int as lim, r.allowed, r.retry_after_s from (values {ph}) as v(k, w, l), lateral app.rl_hit(v.k, v.w::int, v.l::int) as r",
                        params,
                    )
                    rl_rows = await cur.fetchall()
                    bad = [x for x in rl_rows if not x["allowed"]]
                    if bad:
                        worst = max(bad, key=lambda x: int(x["retry_after_s"]))
                        blocked_retry, blocked_limit = int(worst["retry_after_s"]), int(worst["lim"])
                if blocked_retry is None:
                    cur = await conn.execute(
                        "select id, public_code, created_at, reply_due_at, emergency_notice, idem_body_hash from app.reports where idempotency_key = %s",
                        (idempotency_key,),
                    )
                    replay = await cur.fetchone()
                    # 첫 응답을 못 받고 이메일을 적어 다시 보낸 경우: 같은 민원에 주소만 더한다(이미 있으면 그대로) → 접수증의 메일 안내가 거짓이 되지 않는다
                    if replay is not None and email and bytes(replay["idem_body_hash"] or b"") == body_hash:
                        cur = await conn.execute("select email from app.report_contacts where report_id = %s", (replay["id"],))
                        have = await cur.fetchone()
                        saved = 1 if have and have["email"] == email else 0  # 같은 주소가 이미 있으면 그대로(통신 재시도로 한도를 또 쓰지 않게)
                        if not saved and await mail_ok(conn):
                            # 지우는 날은 처음 접수한 때부터 센다(접수 30일·최종 회신 7일). 이미 지난 민원·숨긴 민원에는 주소를 다시 넣지 않는다
                            cur = await conn.execute(
                                "insert into app.report_contacts (report_id, email, purge_at)"
                                " select r.id, %s, x.purge_at from app.reports r, lateral (select least(r.created_at + interval '30 days',"
                                "   coalesce((select min(f.approved_at) from app.replies f where f.report_id = r.id and f.approved_at is not null"
                                "              and coalesce(f.approved_kind, 'final') = 'final') + interval '7 days', 'infinity'::timestamptz)) as purge_at) x"
                                " where r.id = %s and r.status <> 'hidden' and x.purge_at > now()"
                                " on conflict (report_id) do update set email = excluded.email, consent_at = now()",
                                (email, replay["id"]),
                            )
                            saved = cur.rowcount
                        if not saved:
                            email = None
                if blocked_retry is None and replay is None:
                    cur = await conn.execute(
                        INSERT_SQL,
                        {
                            "qr": body.qr_token, "urg": rule.urgency, "cat": rule.category, "lang": body.lang, "text": masked,
                            "shown": shown, "emerg": emergency, "dh": dh, "idem": idempotency_key, "bh": body_hash, "suffix": _suffix(), "is_test": _qa_test_call(request, masked),
                        },
                    )
                    row = await cur.fetchone()
                    if row is not None and email:  # 같은 트랜잭션: 접수와 주소 저장이 함께 되거나 함께 안 된다
                        if await mail_ok(conn):
                            await conn.execute("insert into app.report_contacts (report_id, email) values (%s, %s)", (row["id"], email))
                        else:
                            email = None
            break
        except psycopg.errors.UniqueViolation as e:
            name = e.diag.constraint_name or ""
            if "idempotency" in name:
                replay = None
                continue  # 다음 시도에서 재전송으로 처리
            continue  # public_code 충돌: 다른 접미사로 다시
    if blocked_retry is not None:
        raise ApiError(429, "RATE_LIMITED", retry_after_s=blocked_retry, headers=rl_headers(blocked_limit))
    if replay is not None:
        if bytes(replay["idem_body_hash"] or b"") != body_hash:
            raise ApiError(409, "IDEMPOTENCY_MISMATCH")
        has_mail = bool(email)
        if email:
            await mail.send_now([replay["id"]])
        elif await mail.enabled():  # 이메일 없이 다시 보냈어도 처음에 적은 주소가 있으면 메일이 간다 → 접수증도 그렇게 알린다
            async with db.tx() as conn:
                cur = await conn.execute("select 1 from app.report_contacts where report_id = %s", (replay["id"],))
                has_mail = await cur.fetchone() is not None
        return _with_did(json_response(_create_body(replay["public_code"], replay["created_at"], replay["reply_due_at"], replay["emergency_notice"], has_mail), 200), request, new_did)
    if row is None:
        async with db.tx() as conn:
            cur = await conn.execute("select accepting from app.zones where qr_token = %s and area_id = any(%s)", (body.qr_token, shown))
            z = await cur.fetchone()
        if z is None:
            raise ApiError(404, "INVALID_QR")
        if not z["accepting"]:
            raise ApiError(409, "CONFLICT_STATE", "지금은 민원을 받지 않는 구역이에요.")
        raise ApiError(500, "INTERNAL")
    # 커밋 뒤 최대 4초(가게·당번·운영 기기). 실패해도 접수 응답은 그대로. 이메일을 적었으면 접수 확인 메일도 같이 보낸다
    await asyncio.gather(push.push_now([row["id"]]), *([mail.send_now([row["id"]])] if email else []))
    return _with_did(json_response(_create_body(row["public_code"], row["created_at"], row["reply_due_at"], row["emergency_notice"], bool(email)), 201), request, new_did)


def _mail_cap_addr(email: str) -> str:
    """메일 한도 키용 정규화 주소(L16): 소문자, `+태그` 제거, gmail 은 점도 제거(googlemail.com 은 gmail.com)."""
    local, _, domain = email.strip().lower().rpartition("@")
    local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        domain, local = "gmail.com", local.replace(".", "")
    return f"{local}@{domain}"


def _with_did(resp: Response, request: Request, new_did: str | None) -> Response:
    """쿠키가 없던 기기에 기기 쿠키를 심는다(구역 조회와 같은 속성)."""
    if new_did:
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        resp.set_cookie("dalbit_did", sign_did(new_did), max_age=365 * 86400, httponly=True, secure=secure, samesite="lax", path="/")
    return resp


def _check_code_token(public_code: str, t: str | None) -> None:
    """토큰이 틀리거나 형식이 잘못되면 없는 번호와 똑같이 404."""
    if not CODE_RE.match(public_code) or not t or not TOKEN_RE.match(t) or not token_ok(public_code, t):
        raise ApiError(404, "NOT_FOUND")


@router.post("/api/v1/public/reports/{public_code}/classify")
async def classify_report(public_code: str, request: Request, t: str | None = None):
    enforce_mem(request, "classify", 600, 600)
    _check_code_token(public_code, t)
    async with db.tx() as conn:
        cur = await conn.execute("select id, ai_attempted_at from app.reports where public_code = %s and archived_at is null", (public_code,))
        row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    if row["ai_attempted_at"] is not None:
        return no_content()  # 건당 AI 1회(S-09): 이미 시도했으면 AI·예산을 건드리지 않는다. 굳은 건은 classify_pending 이 다시 집는다
    # 아직 안 한 건도 같은 접수번호로 반복 호출하지 못하게 DB로 센다(인스턴스 메모리 한도는 함수 인스턴스마다 따로라 믿을 수 없다)
    await enforce_db(request, "classify", 5, 600, per="device", fallback=public_code)
    try:
        from app.domain.ai import pipeline

        await asyncio.wait_for(pipeline.refine_report(row["id"], "request"), timeout=5.0)
    except Exception as e:  # AI가 실패해도 204(규칙 분류가 남는다). 본문은 로그에 남기지 않는다.
        log.warning("classify failed: %s", type(e).__name__)
    return no_content()


STEPS = ("received", "acked", "resolved", "replied")

STATUS_SQL = """
select r.id, r.public_code, z.name as zone_name, r.status::text as status, v.effective_status::text as eff_status,
       r.created_at, r.acked_at, r.resolved_at, r.replied_at, r.escalated_at, r.hidden_at, r.reply_due_at,
       r.emergency_notice, r.feedback_score, r.is_demo_case, r.demo_shift_min,
       (select to_jsonb(x) from (select approved_text as text, approved_text_ko as text_ko, lang, approved_at, approved_kind as kind
                                   from app.replies where report_id = r.id and approved_at is not null
                                  order by approved_at desc limit 1) x) as reply,
       (select coalesce(jsonb_agg(jsonb_build_object('at', y.approved_at, 'kind', y.approved_kind) order by y.approved_at), '[]'::jsonb)
          from app.replies y where y.report_id = r.id and y.approved_at is not null and y.approved_kind = 'progress') as progress,
       (select min(f.approved_at) from app.replies f
         where f.report_id = r.id and f.approved_at is not null and coalesce(f.approved_kind, 'final') = 'final') as final_at
  from app.reports r join app.zones z on z.id = r.zone_id join app.v_report_state v on v.id = r.id
 where r.public_code = %s and r.archived_at is null and not r.is_sandbox
"""


def _t(v: Any) -> str | None:
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    return iso(v)


def build_public_status(r: dict[str, Any], poll: dict[str, Any], now: datetime) -> dict[str, Any]:
    # '회신' 단계는 최종 회신 시각이다. replied_at(첫 회신, 진행 안내 포함)은 기한 집계용이라 여기서 쓰지 않는다:
    # 진행 안내만 받은 민원인에게 4단계 완료·만족도 단추가 보이면 안 된다(openapi ReplyRequest.kind progress = 상태는 그대로).
    final_at = r.get("final_at", r["replied_at"])
    done = {"received": r["created_at"], "acked": r["acked_at"], "resolved": r["resolved_at"], "replied": final_at}
    step = "received"
    for s in STEPS:
        if done[s] is not None:
            step = s
    timeline = [{"at": iso(r["created_at"]), "kind": "received"}]
    for kind, val in (("acked", r["acked_at"]), ("resolved", r["resolved_at"]), ("replied", final_at), ("escalated", r["escalated_at"]), ("hidden", r["hidden_at"])):
        if val is not None:
            timeline.append({"at": _t(val), "kind": kind})
    for p in r["progress"] or []:
        timeline.append({"at": _t(p["at"]), "kind": "progress_note"})
    timeline.sort(key=lambda x: str(x["at"]))
    reply = None
    if r["reply"]:
        rp = r["reply"]
        reply = {"text": rp["text"], "lang": rp["lang"], "text_ko": rp.get("text_ko"), "approved_at": _t(rp["approved_at"]), "kind": rp.get("kind") or "final"}
    status = r["eff_status"]
    scale = max(float(poll.get("scale", 1)), 1.0)
    if status in ("replied", "hidden"):
        poll_after = 0
    # 인계(escalated) 뒤에도 최종 회신이 올 수 있어 멈추지 않고 느린 주기로 계속 묻는다.
    elif status == "escalated" or (now - r["created_at"]).total_seconds() > float(poll.get("reporter_slow_after_s", 600)):
        poll_after = int(poll.get("reporter_slow_ms", 15000) * scale)
    else:
        poll_after = int(poll.get("reporter_ms", 3000) * scale)
    out: dict[str, Any] = {
        "public_code": r["public_code"],
        "zone_name": r["zone_name"],
        "status": status,
        "step": step,
        "steps": [{"key": s, "done_at": iso(done[s])} for s in STEPS],
        "timeline": timeline,
        "reply": reply,
        "reply_due_at": iso(r["reply_due_at"]),
        "emergency_notice": r["emergency_notice"],
        "feedback_allowed": final_at is not None and r["feedback_score"] is None,
        "feedback_score": r["feedback_score"],
        "poll_after_ms": poll_after,
    }
    if r["is_demo_case"]:
        out["is_demo_case"] = True
        out["demo_shift_min"] = r["demo_shift_min"]
    return out


@router.get("/api/v1/public/reports/{public_code}")
async def get_public_report(public_code: str, request: Request, t: str | None = None, if_none_match: Annotated[str | None, Header()] = None):
    _check_code_token(public_code, t)  # 토큰이 먼저: 접수번호만 아는 남이 한도를 채워 진짜 민원인을 막지 못하게
    enforce_mem(request, "rstatus", 60, 60, per="device", fallback=public_code)
    async with db.tx() as conn:
        cur = await conn.execute(STATUS_SQL, (public_code,))
        r = await cur.fetchone()
    if r is None:
        raise ApiError(404, "NOT_FOUND")
    poll = await appsettings.get("poll", {}) or {}
    now = datetime.now(UTC)
    body = build_public_status(r, poll, now)
    # ETag: 바뀌는 값(server_time)을 뺀 내용으로. 폴링 304를 위해.
    etag = '"' + hashlib.sha1(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20] + '"'
    headers = {"Cache-Control": "private, no-store", "ETag": etag}
    if if_none_match and etag in [x.strip().removeprefix("W/") for x in if_none_match.split(",")]:
        return Response(status_code=304, headers=headers)
    body["server_time"] = iso(now)
    return json_response(body, 200, cache="private, no-store", headers={"ETag": etag})


@router.post("/api/v1/public/reports/{public_code}/feedback")
async def send_feedback(public_code: str, body: FeedbackRequest, request: Request, t: str | None = None):
    _check_code_token(public_code, t)
    await enforce_db(request, "feedback", 10, 600, per="device", fallback=public_code)  # POST 한도는 DB로 센다
    async with db.tx() as conn:
        cur = await conn.execute(
            "with u as (update app.reports set feedback_score = %s, feedback_at = now() "
            " where public_code = %s and feedback_score is null and archived_at is null "
            " and exists (select 1 from app.replies f where f.report_id = app.reports.id and f.approved_at is not null"
            "             and coalesce(f.approved_kind, 'final') = 'final') "
            " returning id), e as (insert into app.report_events (report_id, type, actor_role, detail) "
            " select id, 'feedback', 'resident', jsonb_build_object('score', %s::int) from u returning 1) "
            "select (select count(*) from u) as updated, "
            " (select exists (select 1 from app.replies f where f.report_id = x.id and f.approved_at is not null"
            "   and coalesce(f.approved_kind, 'final') = 'final') from app.reports x where x.public_code = %s) as replied, "
            " (select feedback_score is not null from app.reports where public_code = %s) as has_score",
            (body.score, public_code, body.score, public_code, public_code),
        )
        r = await cur.fetchone()
    if r and r["updated"]:
        return no_content()
    if r is None or r["replied"] is None:
        raise ApiError(404, "NOT_FOUND")
    if not r["replied"]:
        raise ApiError(409, "CONFLICT_STATE", "회신이 온 뒤에 남길 수 있어요.")
    raise ApiError(409, "ALREADY_DONE")


_ = key_hash  # 다른 모듈이 같은 해시를 쓴다
