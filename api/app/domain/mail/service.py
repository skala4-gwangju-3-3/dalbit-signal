"""민원인 회신 메일: 스위치·환경 변수 확인, 메일 글 만들기, 선점·발송·재시도.

보낼 메일 대기는 DB 트리거(0100 app.mail_enqueue)가 넣는다. 여기서는 꺼내서 보내기만 한다.
이메일 주소는 app.report_contacts 에만 있다. 로그·응답·AI 호출에 넣지 않는다(로그에는 오류 종류 이름만).
발송 실패는 접수·회신 승인 응답을 막지 않는다(send_now 는 예외를 삼킨다).
스위치(app.settings features.reply_email)와 환경 변수(MAIL_SMTP_USER·MAIL_SMTP_PASSWORD)가 모두 있어야 켜진다.
꺼져 있으면 이 모듈은 새 표(0100)를 건드리지 않는다 → 마이그레이션 전 DB 에서도 옛 흐름 그대로.
"""
from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import smtplib
import ssl
import time
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any
from uuid import UUID

from app.core import appsettings, db
from app.core.http import status_token

log = logging.getLogger("dalbit.mail")
KST = timezone(timedelta(hours=9))

# 허용 글자만 받는다(DB 제약 app.report_contacts·웹 검사와 글자 하나까지 같은 식: 시험이 세 곳을 대조한다).
# 따옴표·쉼표·괄호·= 같은 글자를 받으면 메일 머리줄에서 주소가 갈라지거나 메일을 못 만든다.
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
EMAIL_DAILY_LIMIT = 5  # 같은 이메일로 하루에 메일을 받는 민원 수(넘으면 민원은 받고 메일만 안 보낸다)
EMAIL_IP_HOURLY_LIMIT = 60  # 같은 IP 에서 한 시간에 메일을 받는 민원 수(행사장은 공인 IP 하나를 같이 쓴다). 한 곳에서 하루 상한을 금방 채우지 못하게
DAILY_SEND_CAP = 300  # 하루에 보내는 메일 수 상한(보내는 계정의 하루 한도·정지를 피한다). 넘으면 대기에 남는다
SMTP_TIMEOUT_S = 5.0
IMMEDIATE_BUDGET_S = 4.0  # 요청 안 즉시 발송 상한(넘으면 cron 이 마저). 웹 푸시와 같은 4초라 응답이 더 늦어지지 않는다
PAUSE_AFTER_FAIL_S = 300.0  # 즉시 발송이 통째로 실패하면(SMTP 접속 불가 등) 5분 동안은 cron 에만 맡긴다 → 접수·승인 응답이 매번 느려지지 않게
TLS_PORTS = (465, 587)
MAX_ATTEMPTS = 5
RETRY_MIN = (1, 5, 15, 60)  # n번째 실패 뒤 기다리는 분
STALE_HOURS = 24  # 만든 지 하루 넘은 미발송 메일은 건너뜀


def clean_email(value: str | None) -> str | None:
    """앞뒤 공백을 뗀 주소. 비었거나 형식이 틀리면 None. 영문·숫자와 . _ % + - 만 받는다."""
    v = (value or "").strip()
    return v if 6 <= len(v) <= 254 and EMAIL_RE.fullmatch(v) else None


# ---- 스위치·환경 변수 ----------------------------------------------------------
def smtp_conf() -> tuple[str, int, str, str, str] | None:
    """(호스트, 포트, 계정, 비밀번호, 보내는 주소). 계정·비밀번호가 없으면 None. 값은 로그에 남기지 않는다.
    보내는 주소는 MAIL_FROM, 없으면 계정(네이버·Gmail 은 로그인한 계정의 주소로만 보낼 수 있다)."""
    user = os.environ.get("MAIL_SMTP_USER", "").strip()
    pw = os.environ.get("MAIL_SMTP_PASSWORD", "").strip()
    sender = os.environ.get("MAIL_FROM", "").strip() or user
    if not user or not pw or "@" not in sender:
        return None
    try:
        port = int(os.environ.get("MAIL_SMTP_PORT", "465"))
    except ValueError:
        return None
    if port not in TLS_PORTS:  # 465(암묵 TLS)·587(STARTTLS)만. 그 밖의 포트는 TLS 없이 로그인·발송하게 되므로 설정 오류로 본다
        return None
    return os.environ.get("MAIL_SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com", port, user, pw, sender


_tables_ok = False  # 0100 의 두 표가 있는 것을 한 번 확인하면 다시 묻지 않는다(인스턴스 메모리)


async def _tables() -> bool:
    global _tables_ok
    if not _tables_ok:
        async with db.tx() as conn:
            cur = await conn.execute("select to_regclass('app.report_contacts') is not null and to_regclass('app.mail_outbox') is not null as ok")
            r = await cur.fetchone()
        _tables_ok = bool(r and r["ok"])
    return _tables_ok


async def enabled() -> bool:
    """스위치 + 환경 변수 + 0100 의 표. 마이그레이션 전에 스위치만 켜도(실수) 예전 흐름 그대로다."""
    f = await appsettings.get("features", {}) or {}
    return bool(f.get("reply_email") is True and smtp_conf() is not None and await _tables())


def link_base() -> str:
    return (os.environ.get("APP_BASE_URL", "").strip() or "https://dalbit-signal.vercel.app").rstrip("/")


# ---- 메일 글 -------------------------------------------------------------------
# 용어: 민원인·상생지원단·회신·진행 안내·지자체 이관. 법에 따른 정식 민원처럼 읽히지 않게 쓴다(기한은 목표).
TEXTS: dict[str, dict[str, Any]] = {
    "ko": {
        "brand": "달빛신호등",
        "subject": {"received": "민원이 접수됐어요", "progress": "상생지원단이 진행 상황을 알려 드려요",
                    "final": "상생지원단 회신이 도착했어요", "escalated": "민원을 지자체 이관 목록에 올렸어요"},
        "state": {"received": "접수", "progress": "조치 중", "final": "회신 완료", "escalated": "지자체 이관"},
        "lead": {
            "received": "{due}까지 회신을 드리는 것이 목표예요. 진행 안내와 회신도 이 주소로 보내 드려요.",
            "progress": "상생지원단이 보낸 진행 안내예요. 조치가 끝나면 회신을 다시 보내 드려요.",
            "final": "상생지원단이 조치를 마치고 회신을 보냈어요.",
            "escalated": "상생지원단이 현장에서 끝내지 못해 지자체 이관 목록에 올렸어요. 이 서비스 안의 목록이며 공식 민원 접수는 아니에요. 회신이 오면 다시 메일로 알려 드려요.",
        },
        "code": "접수번호", "zone": "구역", "now": "지금 상태",
        "reply": {"progress": "진행 안내", "final": "상생지원단 회신"},
        "open": "내 민원 보기",
        "foot": ["위급하면 112·119에 먼저 전화하세요.",
                 "익명으로 생활 불편을 받는 창구이며 법에 따른 정식 민원이 아니에요. 정식 답변이 필요하면 120에 내 주세요.",
                 "이 메일은 민원을 낼 때 적어 주신 주소로만 보내요. 답장은 상생지원단에 전달되지 않아요.",
                 "이메일은 최종 회신 7일 뒤(회신이 없어도 접수 30일 뒤) 지워요."],
    },
    "en": {
        "brand": "Dalbit Signal",
        "subject": {"received": "We received your report", "progress": "An update on your report",
                    "final": "A reply to your report has arrived", "escalated": "Your report was added to the local government handover list"},
        "state": {"received": "Received", "progress": "In progress", "final": "Replied", "escalated": "Sent to local government"},
        "lead": {
            "received": "Our goal is to reply by {due}. Progress updates and the reply will also come to this address.",
            "progress": "This is a progress update from the Coexistence Support Team. We will send the reply when the work is done.",
            "final": "The Coexistence Support Team finished its work and sent a reply.",
            "escalated": "The Coexistence Support Team could not finish this on site, so it was added to the local government handover list. This list is inside this service and is not an official complaint filing. We will email you again when a reply arrives.",
        },
        "code": "Report number", "zone": "Zone", "now": "Status",
        "reply": {"progress": "Progress update", "final": "Reply from the Coexistence Support Team"},
        "open": "View my report",
        "foot": ["In an emergency, call 112 or 119 first.",
                 "This is an anonymous channel for everyday problems, not an official complaint under the law. If you need an official answer, please submit it to 120.",
                 "This email is sent only to the address you entered with your report. Replies to this email do not reach the Coexistence Support Team.",
                 "We delete your email address 7 days after the final reply (or 30 days after your report if there is no reply)."],
    },
    "zh": {
        "brand": "Dalbit Signal",
        "subject": {"received": "已受理您的举报", "progress": "共生支援团发来了进展通知",
                    "final": "共生支援团的回复已送达", "escalated": "您的举报已列入地方政府移交清单"},
        "state": {"received": "已受理", "progress": "处理中", "final": "已回复", "escalated": "已转交地方政府"},
        "lead": {
            "received": "我们的目标是在{due}前回复。进展通知和回复也会发到这个邮箱。",
            "progress": "这是共生支援团发来的进展通知。处理完成后会再发送回复。",
            "final": "共生支援团已完成处理并发送了回复。",
            "escalated": "共生支援团未能在现场解决，已列入地方政府移交清单。该清单属于本服务内部，并非正式投诉受理。收到回复后会再次发邮件通知您。",
        },
        "code": "受理编号", "zone": "区域", "now": "当前状态",
        "reply": {"progress": "进展通知", "final": "共生支援团回复"},
        "open": "查看我的举报",
        "foot": ["如遇紧急情况，请先拨打112或119。",
                 "这是匿名受理生活不便的渠道，并非法律规定的正式投诉。如需正式答复，请向120提交。",
                 "此邮件只发送到您提交举报时填写的邮箱。回复此邮件不会转达给共生支援团。",
                 "邮箱地址将在最终回复7天后删除（没有回复时在受理30天后删除）。"],
    },
    "ja": {
        "brand": "Dalbit Signal",
        "subject": {"received": "通報を受け付けました", "progress": "共生支援団から進捗のお知らせです",
                    "final": "共生支援団からの返信が届きました", "escalated": "通報を自治体への引き継ぎ一覧に載せました"},
        "state": {"received": "受付", "progress": "対応中", "final": "返信済み", "escalated": "自治体に引継ぎ"},
        "lead": {
            "received": "{due}までに返信することを目標にしています。進捗のお知らせと返信もこのアドレスに送ります。",
            "progress": "共生支援団からの進捗のお知らせです。対応が終わりましたら改めて返信を送ります。",
            "final": "共生支援団が対応を終え、返信を送りました。",
            "escalated": "共生支援団が現場で解決できなかったため、自治体への引き継ぎ一覧に載せました。この一覧は本サービス内のもので、正式な苦情受付ではありません。返信が届きましたら再度メールでお知らせします。",
        },
        "code": "受付番号", "zone": "区域", "now": "現在の状況",
        "reply": {"progress": "進捗のお知らせ", "final": "共生支援団からの返信"},
        "open": "通報の状況を見る",
        "foot": ["緊急の場合は、まず112・119に電話してください。",
                 "匿名で生活上の困りごとを受け付ける窓口で、法律に基づく正式な苦情ではありません。正式な回答が必要な場合は120に提出してください。",
                 "このメールは通報時に入力されたアドレスにのみ送信しています。返信しても共生支援団には届きません。",
                 "メールアドレスは最終返信の7日後(返信がない場合は受付の30日後)に削除します。"],
    },
}


def _due(t: datetime | None, lang: str) -> str:
    if t is None:
        return ""
    k = t.astimezone(KST)
    if lang == "ko":
        return f"{k.month}월 {k.day}일 {k:%H:%M}"
    if lang in ("zh", "ja"):
        return f"{k.month}月{k.day}日 {k:%H:%M}"
    return f"{k:%b} {k.day}, {k:%H:%M} (KST)"


def build(row: dict[str, Any], sender: str) -> EmailMessage:
    """대기 한 줄(+민원·구역·회신 글) → 메일. 글은 민원을 낸 언어로, 큰 글씨 HTML 과 텍스트 대체를 함께."""
    lang: str = str(row["lang"]) if row.get("lang") in TEXTS else "ko"
    tx = TEXTS[lang]
    kind = row["kind"]
    code = row["public_code"]
    url = f"{link_base()}/s/{code}?t={status_token(code)}"
    lead = tx["lead"][kind].format(due=_due(row.get("reply_due_at"), lang))
    reply = (row.get("reply_text") or "").strip() if kind in ("progress", "final") else ""
    facts = [(tx["code"], code), (tx["zone"], row.get("zone_name") or ""), (tx["now"], tx["state"][kind])]

    text = [tx["subject"][kind], "", *[f"{k}: {v}" for k, v in facts], "", lead]
    if reply:
        text += ["", f"[{tx['reply'][kind]}]", reply]
    text += ["", f"{tx['open']}: {url}", "", *tx["foot"]]

    e = html.escape
    rows = "".join(
        f'<tr><td style="padding:6px 16px 6px 0;color:#555;white-space:nowrap">{e(k)}</td>'
        f'<td style="padding:6px 0;font-weight:700">{e(v)}</td></tr>' for k, v in facts
    )
    reply_html = (
        f'<p style="margin:24px 0 6px;color:#555">{e(tx["reply"][kind])}</p>'
        f'<p style="margin:0;padding:16px;border:1px solid #d0d5dd;border-radius:12px;white-space:pre-wrap">{e(reply)}</p>'
        if reply else ""
    )
    foot = "".join(f'<p style="margin:6px 0">{e(x)}</p>' for x in tx["foot"])
    keep = "word-break:keep-all" if lang == "ko" else ""  # 한국어는 낱말 중간에서 줄을 바꾸지 않는다(중국어·일본어에 쓰면 줄이 안 바뀐다)
    body = (
        f'<!doctype html><html lang="{lang}"><body style="margin:0;padding:24px 16px;background:#f4f5f7">'
        f'<div style="max-width:560px;margin:0 auto;padding:28px 24px;background:#fff;border-radius:16px;'
        f"font-family:-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo','Malgun Gothic','Noto Sans KR',sans-serif;"
        f'font-size:18px;line-height:1.6;color:#111;overflow-wrap:break-word;{keep}">'
        f'<p style="margin:0 0 4px;font-size:15px;color:#555">{e(tx["brand"])}</p>'
        f'<h1 style="margin:0 0 16px;font-size:24px;line-height:1.35">{e(tx["subject"][kind])}</h1>'
        f'<table role="presentation" style="border-collapse:collapse;font-size:18px">{rows}</table>'
        f'<p style="margin:20px 0 0">{e(lead)}</p>{reply_html}'
        f'<p style="margin:28px 0"><a href="{e(url, quote=True)}" style="display:inline-block;padding:14px 28px;'
        f'background:#1f3a8a;color:#fff;border-radius:12px;font-weight:700;text-decoration:none">{e(tx["open"])}</a></p>'
        f'<div style="border-top:1px solid #e4e7ec;padding-top:14px;font-size:14px;color:#555">{foot}</div>'
        f"</div></body></html>"
    )

    msg = EmailMessage()
    msg["Subject"] = f"[{tx['brand']}] {tx['subject'][kind]} ({code})"
    msg["From"] = formataddr((tx["brand"], sender))
    msg["To"] = row["email"]
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2] or "localhost")
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content("\n".join(text))
    msg.add_alternative(body, subtype="html")
    return msg


# ---- 보내기 -------------------------------------------------------------------
def _tls() -> ssl.SSLContext:
    """인증서 묶음을 certifi 로 고정한다(서버리스 이미지에 시스템 인증서가 없어도 같은 결과)."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _smtp_send(msgs: list[EmailMessage], conf: tuple[str, int, str, str, str], deadline: float | None) -> list[str | None]:
    """한 연결로 여러 통. 통마다 None(성공) 또는 오류 종류 이름. 접속·로그인이 깨지면 남은 통 모두 같은 오류."""
    if os.environ.get("MAIL_DRY_RUN") == "1":  # 시험: 네트워크 없이 보낸 것으로 본다(실제 주소로 보내지 않게)
        return [None] * len(msgs)
    host, port, user, pw, _sender = conf
    out: list[str | None] = []
    try:
        ctx = _tls()
        if port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=SMTP_TIMEOUT_S, context=ctx)
        else:
            server = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_S)
            if port == 587:
                server.starttls(context=ctx)
        with server:
            server.login(user, pw)
            for m in msgs:
                if deadline is not None and time.monotonic() > deadline:
                    out.append("Budget")  # 시간 안에 못 보낸 통은 cron 이 마저
                    continue
                try:
                    server.send_message(m)
                    out.append(None)
                except Exception as e:  # noqa: BLE001  한 통이 깨져도 나머지는 보낸다
                    out.append(type(e).__name__)
    except (smtplib.SMTPException, OSError) as e:
        out += [type(e).__name__] * (len(msgs) - len(out))
    return out


CLAIM = """
with c as (select id from app.mail_outbox
            where ((state is null and next_try_at <= now()) or (state = 'sending' and claimed_at < now() - interval '5 minutes'))
              and attempts < %(max)s
              and created_at > now() - make_interval(hours => %(stale)s)
              and (%(rids)s::uuid[] is null or report_id = any(%(rids)s::uuid[]))
            order by (kind = 'received'), id limit %(lim)s for update skip locked)
update app.mail_outbox o set state = 'sending', claimed_at = now(), attempts = o.attempts + 1 from c where o.id = c.id returning o.id
"""
# 직원 회신·진행 안내·이관(kind <> 'received')을 '접수됨' 확인보다 먼저 맡는다: 방이 모자라도 직원 회신이 접수 확인에 밀리지 않게
# cron 때만: 다섯 번 넘게 맡았던 것은 failed, 하루 넘은 것은 skipped 로 닫는다(맡은 채 멈춘 것 포함)
CLOSE_OLD = """
update app.mail_outbox set state = case when attempts >= %(max)s then 'failed' else 'skipped' end
 where (state is null or (state = 'sending' and claimed_at < now() - interval '5 minutes'))
   and (attempts >= %(max)s or created_at <= now() - make_interval(hours => %(stale)s))
"""
ROWS = """
select o.id, o.kind, o.attempts, c.email, r.public_code, r.lang, r.reply_due_at, z.name as zone_name, rp.approved_text as reply_text
  from app.mail_outbox o
  join app.reports r on r.id = o.report_id and r.archived_at is null and not r.is_sandbox and r.status <> 'hidden'
  join app.report_contacts c on c.report_id = o.report_id
  join app.zones z on z.id = r.zone_id
  left join app.replies rp on rp.id = o.reply_id
 where o.id = any(%s) order by o.id
"""


async def dispatch(report_ids: Iterable[UUID | str] | None = None, *, budget_s: float | None = None, limit: int = 20) -> dict[str, Any]:
    """보낼 메일을 선점(state='sending', skip locked → 즉시 발송과 cron 이 겹쳐도 한 번만)하고 보낸 뒤 done·대기(재시도)·failed·skipped 로 닫는다."""
    conf = smtp_conf()
    if conf is None or not await enabled():
        return {"enabled": False, "claimed": 0, "sent": 0}
    deadline = time.monotonic() + budget_s if budget_s else None
    rids = [str(x) for x in report_ids] if report_ids is not None else None
    params = {"stale": STALE_HOURS, "rids": rids, "lim": limit, "max": MAX_ATTEMPTS}
    async with db.tx() as conn:
        if rids is None:
            await conn.execute(CLOSE_OLD, params)
        # 발송기들이 방(room)을 계산하는 동안 서로 끼어들지 못하게 같은 트랜잭션에서 잠그고, 보낸 것(done)뿐 아니라 보내는 중(sending)도 센다.
        # 잠금은 이 트랜잭션이 끝날 때(선점 커밋) 풀리므로, 다음 발송기는 방금 선점한 행까지 센 값으로 계산한다.
        await conn.execute("select pg_advisory_xact_lock(hashtext('dalbit_mail_cap'))")
        cur = await conn.execute(
            "select count(*) as n from app.mail_outbox where (state = 'done' and sent_at > now() - interval '1 day')"
            " or (state = 'sending' and claimed_at > now() - interval '1 day')"
        )
        room = DAILY_SEND_CAP - int((await cur.fetchone())["n"])
        if room <= 0:  # 하루 상한: 대기에 남겨 둔다(하루가 지나면 CLOSE_OLD 가 닫는다)
            return {"enabled": True, "claimed": 0, "sent": 0}
        ids = [int(r["id"]) for r in await (await conn.execute(CLAIM, {**params, "lim": min(limit, room)})).fetchall()]
    if not ids:
        return {"enabled": True, "claimed": 0, "sent": 0}
    broken: list[tuple[int, int, str]] = []  # 메일을 만들 수 없는 행: 그 행만 실패로 닫는다(같은 묶음의 다른 메일을 막지 않게)
    try:
        async with db.tx() as conn:
            found = await (await conn.execute(ROWS, (ids,))).fetchall()
        rows, msgs = [], []
        for r in found:
            try:
                msgs.append(build(r, conf[4]))
                rows.append(r)
            except Exception as e:  # noqa: BLE001
                broken.append((int(r["id"]), MAX_ATTEMPTS, type(e).__name__))
        results = await asyncio.to_thread(_smtp_send, msgs, conf, deadline) if msgs else []
    except Exception as e:  # noqa: BLE001  보내다 깨지면 선점을 풀어 1분 뒤 cron 이 다시 하게 한다(CLAIM 이 다섯 번까지만 맡는다)
        log.warning("mail dispatch failed: %s", type(e).__name__)
        async with db.tx() as conn:
            await conn.execute(
                "update app.mail_outbox set state = null, next_try_at = now() + interval '1 minute' where id = any(%s) and state = 'sending'", (ids,)
            )
        raise
    sent = [int(r["id"]) for r, res in zip(rows, results, strict=True) if res is None]
    failed = broken + [(int(r["id"]), int(r["attempts"]), str(res)[:80]) for r, res in zip(rows, results, strict=True) if res is not None]
    gone = [i for i in ids if i not in {int(r["id"]) for r in found}]  # 주소가 지워졌거나 숨긴·보관된 민원
    async with db.tx() as conn:
        # state = 'sending' 일 때만 적는다: 5분 넘게 멈췄다가 늦게 끝난 발송이, 그 사이 다시 맡은 쪽의 결과를 덮지 않게
        if sent:
            await conn.execute(
                "update app.mail_outbox set state = 'done', sent_at = now(), last_error = null where id = any(%s) and state = 'sending'", (sent,)
            )
        if gone:
            await conn.execute("update app.mail_outbox set state = 'skipped' where id = any(%s) and state = 'sending'", (gone,))
        for oid, attempts, err in failed:
            if err == "Budget":  # 시도한 것이 아니다 → 횟수를 되돌리고 바로 다시
                await conn.execute("update app.mail_outbox set state = null, attempts = attempts - 1 where id = %s and state = 'sending'", (oid,))
            elif attempts >= MAX_ATTEMPTS:
                await conn.execute("update app.mail_outbox set state = 'failed', last_error = %s where id = %s and state = 'sending'", (err, oid))
            else:
                await conn.execute(
                    "update app.mail_outbox set state = null, last_error = %s, next_try_at = now() + make_interval(mins => %s)"
                    " where id = %s and state = 'sending'",
                    (err, RETRY_MIN[min(attempts, len(RETRY_MIN)) - 1], oid),
                )
    if failed:
        log.warning("mail send failed: n=%s kinds=%s", len(failed), sorted({f[2] for f in failed}))
    return {"enabled": True, "claimed": len(ids), "sent": len(sent), "failed": len(failed), "skipped": len(gone)}


_pause_until = 0.0  # 이 시각(monotonic)까지는 요청 안에서 보내지 않는다(인스턴스 메모리)
_running: set[asyncio.Task[Any]] = set()  # 응답 뒤에도 끝까지 가야 하는 발송(루프는 태스크를 약하게만 잡는다)


def _on_dispatch_done(t: asyncio.Task[Any]) -> None:
    """끝난 발송 태스크를 집합에서 빼고, 예외를 꺼내 '처리되지 않은 예외' 경고를 막는다."""
    _running.discard(t)
    if not t.cancelled():
        t.exception()


async def send_now(report_ids: Iterable[UUID | str]) -> None:
    """커밋 뒤 같은 요청 안에서 바로 발송. 무슨 일이 있어도 예외를 밖으로 내지 않는다(응답을 막지 않음)."""
    global _pause_until
    try:
        ids = [x for x in report_ids if x]
        if not ids or time.monotonic() < _pause_until or not await enabled():
            return
        # shield: 시간이 넘어 응답을 먼저 돌려줘도 발송은 끝까지 가서 결과를 적는다(중간에 끊으면 '보내는 중'으로 남아 5분 뒤 한 번 더 간다)
        task = asyncio.ensure_future(dispatch(ids, budget_s=IMMEDIATE_BUDGET_S))
        _running.add(task)
        task.add_done_callback(_on_dispatch_done)
        res = await asyncio.wait_for(asyncio.shield(task), timeout=IMMEDIATE_BUDGET_S + SMTP_TIMEOUT_S)
        if res.get("failed") and not res.get("sent"):
            _pause_until = time.monotonic() + PAUSE_AFTER_FAIL_S
    except TimeoutError:  # 느릴 뿐 실패가 아니다: 발송은 뒤에서 끝까지 간다. 쉬지 않는다
        log.warning("mail send_now slow: answered first")
    except Exception as e:  # noqa: BLE001
        _pause_until = time.monotonic() + PAUSE_AFTER_FAIL_S
        log.warning("mail send_now skipped: %s", type(e).__name__)


async def detail_state(conn: Any, report_id: UUID | str) -> dict[str, int] | None:
    """직원 상세용: 민원인이 메일을 신청한 민원이면 보낸·기다리는·못 보낸 수. 주소는 내지 않는다."""
    cur = await conn.execute(
        "select count(o.id) filter (where o.state = 'done') as sent,"
        "       count(o.id) filter (where o.state is null or o.state = 'sending') as pending,"
        "       count(o.id) filter (where o.state = 'failed') as failed"
        "  from app.report_contacts c left join app.mail_outbox o on o.report_id = c.report_id"
        " where c.report_id = %s group by c.report_id",
        (report_id,),
    )
    r = await cur.fetchone()
    return {"sent": int(r["sent"]), "pending": int(r["pending"]), "failed": int(r["failed"])} if r else None
