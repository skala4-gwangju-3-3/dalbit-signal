"""웹 푸시 보내기: 스위치·키 확인, 주소 허용 목록(SSRF 방지), 알림 글 만들기, 선점·발송·결과 반영.

받는 사람 계산은 DB 함수 app.push_recipients(0093)가 한다(당번표 교대·예비·빈 시간 규칙이 한 곳에 있게).
알림 글에는 신고 원문·요약·이름·전화를 넣지 않는다. 구역·종류 이름·기한 시각만.
발송 실패는 신고 접수·회신 승인 응답을 막지 않는다(push_now 는 예외를 삼킨다).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from app.core import appsettings, db
from app.domain.push import webpush

log = logging.getLogger("dalbit.push")
KST = timezone(timedelta(hours=9))

SEND_TIMEOUT_S = 3.0  # 기기당
IMMEDIATE_BUDGET_S = 4.0  # 요청 안 즉시 발송 상한(넘으면 cron 이 마저)
MAX_FAILS = 5
CONCURRENCY = 16
STALE_MIN = 30  # 만든 지 30분 넘은 미발송 알림은 건너뜀
RECLAIM_MIN = 10  # 선점(sending)한 지 10분 넘도록 끝나지 않은 행은 죽은 발송으로 보고 다시 집는다(P2). 선점 시각은 pushed_at(열 추가 없음)

ALLOWED_HOSTS = frozenset({"fcm.googleapis.com", "updates.push.services.mozilla.com"})
ALLOWED_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
_HOST_RE = re.compile(r"^[a-z0-9.-]+$")

CAT_KO = {"noise": "소음", "trash": "쓰레기·오물", "passage": "통행 방해", "smoking": "흡연", "outdoor_area": "야외 영업", "safety": "안전", "other": "기타"}
HIGH_KINDS = {"ack_overdue", "action_overdue", "escalated", "duty_gap", "reply_due_1h", "handover"}

# 시험이 바꿔 끼운다(httpx.MockTransport). PUSH_DRY_RUN=1 이면 네트워크 없이 201 로 본다(api/tests 가 실제 기기를 울리지 않게).
TRANSPORT: httpx.AsyncBaseTransport | None = None


# ---- 스위치·키 -------------------------------------------------------------
_key_check: dict[tuple[str, str, str], bool] = {}


def keys() -> tuple[str, str, str] | None:
    """(공개 키, 비밀 키, subject). 셋 다 있고 짝이 맞을 때만. 값은 로그에 남기지 않는다."""
    pub = os.environ.get("WEB_PUSH_VAPID_PUBLIC_KEY", "").strip()
    priv = os.environ.get("WEB_PUSH_VAPID_PRIVATE_KEY", "").strip()
    sub = os.environ.get("WEB_PUSH_SUBJECT", "").strip()
    if not (pub and priv and sub) or not sub.startswith(("https://", "mailto:")):
        return None
    k = (pub, priv, sub)
    if k not in _key_check:
        try:
            raw = webpush.b64u_decode(pub)
            _key_check[k] = len(raw) == 65 and raw[0] == 4 and len(webpush.b64u_decode(priv)) == 32 and webpush.public_key_matches(priv, pub)
        except ValueError:
            _key_check[k] = False
    return k if _key_check[k] else None


async def enabled() -> bool:
    s = await appsettings.get("push", {}) or {}
    return bool(s.get("enabled") is True and keys() is not None)


async def config() -> dict[str, Any]:
    k = keys()
    return {"enabled": await enabled(), "vapid_public_key": k[0] if k else None}


# ---- 입력 검사 ---------------------------------------------------------------
def endpoint_ok(url: str) -> bool:
    """https 이고 브라우저 푸시 서비스 호스트일 때만(FCM·Mozilla·Apple·Windows). 그 밖은 SSRF 위험이라 거절."""
    if not isinstance(url, str) or len(url) > 1000 or any(c in url for c in "\r\n\t "):
        return False
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or u.username or u.password or port not in (None, 443) or not host or not _HOST_RE.match(host):
        return False
    if host in ALLOWED_HOSTS:
        return True
    return any(host.endswith(s) and len(host) > len(s) and not host[: -len(s)].endswith(".") for s in ALLOWED_SUFFIXES)


def keys_ok(p256dh: str, auth: str) -> bool:
    try:
        pk, au = webpush.b64u_decode(p256dh), webpush.b64u_decode(auth)
    except ValueError:
        return False
    return len(pk) == 65 and pk[0] == 4 and len(au) == 16


# ---- 알림 글 -------------------------------------------------------------------
def _hm(t: datetime | None) -> str:
    return t.astimezone(KST).strftime("%H:%M") if t else ""


def _span(a: datetime | None, b: datetime | None) -> str:
    return f"{_hm(a)}~{_hm(b)}"


def staff_payload(n: dict[str, Any], role: str) -> dict[str, str]:
    """알림 행 + 신고·구역 정보 → {title, body, url, tag}. 신고 글·요약·이름·전화는 쓰지 않는다."""
    kind = n["kind"]
    rid = n.get("report_id")
    zone = n.get("zone_name") or ""
    area = n.get("area_name") or ""
    cat = CAT_KO.get(n.get("category") or "", "기타")
    base = "/ops" if role in ("ops", "gu") else "/m"
    url = f"{base}?report={rid}" if rid else base
    tag = f"{kind}-{rid or n.get('dedupe_key') or n['id']}"
    if kind == "new_report":
        title = f"새 민원 · {zone}"
        if n.get("urgency") == "urgent" and n.get("ack_due_at") and n.get("created_at"):
            mins = max(1, round((n["ack_due_at"] - n["created_at"]).total_seconds() / 60))
            body = f"긴급 · {mins}분 안에 열람"
        else:
            body = f"{cat} · {_hm(n.get('ack_due_at'))}까지 열람"
    elif kind == "ack_overdue":
        title, body = f"열람 기한 지남 · {zone}", f"{cat} · {_hm(n.get('ack_due_at'))} 기한"
    elif kind == "action_overdue":
        title, body = f"조치 기한 지남 · {zone}", f"{cat} · {_hm(n.get('action_due_at'))} 기한"
    elif kind in ("reply_due_4h", "reply_due_1h"):
        left = "4시간" if kind == "reply_due_4h" else "1시간"
        title, body = f"회신 기한 {left} 전 · {zone}", f"{cat} · {_hm(n.get('reply_due_at'))}까지 회신"
    elif kind == "escalated":
        title, body = f"지자체 이관 · {zone}", f"{cat} · 회신 기한 지남"
    elif kind == "review_needed":
        title, body = f"확인 필요 · {zone}", f"{cat} · 분류를 확인해 주세요"
    elif kind == "zone_alert":
        title, body = f"민원 몰림 · {zone}", "짧은 시간에 민원이 많아요"
    elif kind == "shift_start":
        title, body, url = "곧 근무 시작", f"{area} {_span(n.get('starts_at'), n.get('ends_at'))}", "/m"
    elif kind == "handover":
        title, body, url = f"넘겨받은 미처리 {int(n.get('count') or 0)}건", f"{area} · {_hm(n.get('starts_at'))}부터 상생지원단", "/m"
    elif kind == "duty_gap":
        title, body, url = "상생지원단 빈 시간", f"{area} {_span(n.get('starts_at'), n.get('ends_at'))}", "/ops"
    else:
        title, body = "새 알림", zone or area
    return {"title": title, "body": body, "url": url, "tag": tag}


def resident_payload(public_code: str, open_path: str | None, kind: str) -> dict[str, str]:
    return {"title": "회신이 왔어요", "body": f"민원 {public_code}", "url": open_path or "/", "tag": f"reply-{public_code}-{kind}"}


def test_payload(role: str = "duty") -> dict[str, str]:
    # 누르면 그 역할의 첫 화면으로(운영·자치구가 /m 을 열면 권한 안내가 떴다)
    url = "/ops" if role in ("ops", "gu") else "/m"
    return {"title": "알림 시험", "body": "이 기기로 달빛신호등 알림이 옵니다", "url": url, "tag": f"test-{int(time.time())}"}


def urgency_of(kind: str, urgent_report: bool = False) -> str:
    return "high" if kind in HIGH_KINDS or (kind == "new_report" and urgent_report) else "normal"


# ---- 보내기 -------------------------------------------------------------------
_vapid_cache: dict[str, tuple[float, str]] = {}


def _authorization(endpoint: str, k: tuple[str, str, str]) -> str:
    u = urlsplit(endpoint)
    aud = f"{u.scheme}://{u.hostname}"
    now = time.time()
    hit = _vapid_cache.get(aud)
    if hit and hit[0] > now + 600:
        return hit[1]
    val = webpush.vapid_authorization(endpoint, k[1], k[0], k[2], now=int(now), ttl_s=12 * 3600)
    _vapid_cache[aud] = (now + 12 * 3600, val)
    return val


def classify(status: int | None) -> str:
    """푸시 서비스 응답 → ok | gone(구독 삭제) | transient(일시 장애: 횟수도 삭제도 없음) | fail(실패 횟수 +1, MAX_FAILS 면 삭제).

    구독을 지우는 것은 서비스가 '없다'고 한 404·410(gone)과, 요청 자체가 계속 거절되는 400·401·403 등(fail 5번)뿐이다.
    5xx·429·시간 초과·연결 실패는 서비스 쪽 흔들림이라 구독을 건드리지 않는다(A-07).
    """
    if status is not None and 200 <= status < 300:
        return "ok"
    if status in (404, 410):
        return "gone"
    if status is None or status == 429 or status >= 500:
        return "transient"
    return "fail"


async def _send_one(client: httpx.AsyncClient, sem: asyncio.Semaphore, k: tuple[str, str, str], dev: dict[str, Any],
                    payload: dict[str, str], urgency: str, ttl: int, timeout_s: float) -> str:
    if not endpoint_ok(dev["endpoint"]):
        return "gone"
    try:
        body = webpush.encrypt_aes128gcm(json.dumps(payload, ensure_ascii=False).encode(), webpush.b64u_decode(dev["p256dh"]), webpush.b64u_decode(dev["auth"]))
    except ValueError:
        return "gone"  # 키가 깨진 구독
    headers = {
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": urgency,
        "Authorization": _authorization(dev["endpoint"], k),
    }
    async with sem:
        try:
            r = await asyncio.wait_for(client.post(dev["endpoint"], content=body, headers=headers), timeout=timeout_s)
            return classify(r.status_code)
        except (TimeoutError, httpx.HTTPError):
            return "transient"
        except (httpx.InvalidURL, ValueError):  # httpx 가 거부하는 저장 주소·헤더: 한 건 때문에 같은 묶음 전체가 멈추지 않게, 못 쓰는 구독으로 치운다(M6)
            return "gone"


def _client() -> httpx.AsyncClient:
    tr = TRANSPORT
    if tr is None and os.environ.get("PUSH_DRY_RUN") == "1":
        tr = httpx.MockTransport(lambda req: httpx.Response(201))
    return httpx.AsyncClient(timeout=SEND_TIMEOUT_S, transport=tr, follow_redirects=False)


async def send_messages(msgs: list[dict[str, Any]], k: tuple[str, str, str], deadline: float | None = None) -> dict[int, str]:
    """msgs: [{sid, endpoint, p256dh, auth, payload, urgency, ttl}] → {sid: 결과}. 같은 기기·같은 tag 는 한 번만."""
    seen: set[tuple[int, str]] = set()
    todo: list[dict[str, Any]] = []
    for m in msgs:
        key = (int(m["sid"]), m["payload"]["tag"])
        if key not in seen:
            seen.add(key)
            todo.append(m)
    if not todo:
        return {}
    timeout_s = SEND_TIMEOUT_S if deadline is None else max(0.5, min(SEND_TIMEOUT_S, deadline - time.monotonic() - 0.3))
    sem = asyncio.Semaphore(CONCURRENCY)
    async with _client() as client:
        res = await asyncio.gather(*[_send_one(client, sem, k, m, m["payload"], m["urgency"], m["ttl"], timeout_s) for m in todo])
    out: dict[int, str] = {}
    for m, r in zip(todo, res, strict=True):
        sid = int(m["sid"])
        # 한 기기에 여러 통이면 하나라도 성공이면 성공, gone 이 있으면 gone, 그 밖엔 fail > transient
        prev = out.get(sid)
        if prev is None:
            out[sid] = r
        else:
            both = (prev, r)
            out[sid] = next(x for x in ("gone", "ok", "fail", "transient") if x in both)
    return out


async def apply_results(conn: Any, results: dict[int, str]) -> dict[str, int]:
    ok = [s for s, r in results.items() if r == "ok"]
    gone = [s for s, r in results.items() if r == "gone"]
    fail = [s for s, r in results.items() if r == "fail"]
    transient = [s for s, r in results.items() if r == "transient"]  # 서비스 쪽 일시 장애: 아무것도 바꾸지 않는다(A-07)
    if ok:
        await conn.execute("update app.push_subscriptions set last_ok_at = now(), fail_count = 0 where id = any(%s)", (ok,))
    if gone:
        await conn.execute("delete from app.push_subscriptions where id = any(%s)", (gone,))
    if fail:
        await conn.execute("update app.push_subscriptions set fail_count = fail_count + 1 where id = any(%s)", (fail,))
        await conn.execute("delete from app.push_subscriptions where id = any(%s) and fail_count >= %s", (fail, MAX_FAILS))
    return {"ok": len(ok), "gone": len(gone), "fail": len(fail), "transient": len(transient)}


CLAIM_N = """
with c as (select id from app.notifications
            where (push_state is null or (push_state = 'sending' and coalesce(pushed_at, created_at) < now() - make_interval(mins => %(reclaim)s)))
              and voided_at is null and created_at > now() - make_interval(mins => %(stale)s)
              and (%(rids)s::uuid[] is null or report_id = any(%(rids)s::uuid[]))
            order by id limit %(lim)s for update skip locked)
update app.notifications n set push_state = 'sending', pushed_at = now() from c where n.id = c.id returning n.id
"""
CLAIM_R = """
with c as (select id from app.resident_pushes
            where (push_state is null or (push_state = 'sending' and coalesce(pushed_at, created_at) < now() - make_interval(mins => %(reclaim)s)))
              and created_at > now() - make_interval(mins => %(stale)s)
              and (%(rids)s::uuid[] is null or report_id = any(%(rids)s::uuid[]))
            order by id limit %(lim)s for update skip locked)
update app.resident_pushes x set push_state = 'sending', pushed_at = now() from c where x.id = c.id returning x.id
"""
STAFF_SQL = """
select n.id, n.kind, n.report_id, n.count, n.starts_at, n.ends_at, n.dedupe_key,
       r.category::text as category, r.urgency::text as urgency, r.created_at, r.ack_due_at, r.action_due_at, r.reply_due_at,
       z.name as zone_name, a.name as area_name, x.role as to_role,
       s.id as sid, s.endpoint, s.p256dh, s.auth
  from app.notifications n
  left join app.reports r on r.id = n.report_id
  left join app.zones z on z.id = r.zone_id
  left join app.areas a on a.id = coalesce(n.area_id, r.area_id)
  cross join lateral (select distinct q.user_id, q.role from app.push_recipients(n.id) q) x
  join app.push_subscriptions s on s.user_id = x.user_id
 where n.id = any(%s)
"""
RESIDENT_SQL = """
select rp.id, rp.kind, r.public_code, s.id as sid, s.endpoint, s.p256dh, s.auth, s.open_path
  from app.resident_pushes rp
  join app.reports r on r.id = rp.report_id and r.archived_at is null and not r.is_sandbox and r.status <> 'hidden'
  join app.push_subscriptions s on s.report_id = rp.report_id
 where rp.id = any(%s)
"""


async def dispatch(report_ids: Iterable[UUID | str] | None = None, *, budget_s: float | None = None, limit: int = 200) -> dict[str, Any]:
    """보낼 알림을 선점(push_state='sending', skip locked → 즉시 발송과 cron 이 겹쳐도 한 번만)하고 보낸 뒤 done·skipped 로 닫는다."""
    if not await enabled():
        if report_ids is None and ((await appsettings.get("push", {}) or {}).get("enabled") is True):
            # 스위치는 켜져 있는데 키가 없다 → DB 의 push_pending() 은 계속 참이라 cron 이 20초마다 빈 호출을 한다(D-11).
            # 30분 창의 미발송을 건너뜀으로 닫아 호출을 멈춘다. 스위치가 꺼져 있으면 DB 가 이미 호출하지 않으므로 아무것도 바꾸지 않는다.
            async with db.tx() as conn:
                await conn.execute("update app.notifications set push_state = 'skipped' where push_state is null")
                await conn.execute("update app.resident_pushes set push_state = 'skipped' where push_state is null")
        return {"enabled": False, "claimed": 0, "sent": 0}
    k = keys()
    assert k is not None
    deadline = time.monotonic() + budget_s if budget_s else None
    rids = [str(x) for x in report_ids] if report_ids is not None else None
    params = {"stale": STALE_MIN, "reclaim": RECLAIM_MIN, "rids": rids, "lim": limit}
    async with db.tx() as conn:
        if rids is None:  # cron 때만: 오래된 미발송은 건너뜀
            await conn.execute(
                "update app.notifications set push_state = 'skipped' where created_at <= now() - make_interval(mins => %s)"
                " and (push_state is null or (push_state = 'sending' and coalesce(pushed_at, created_at) < now() - make_interval(mins => %s)))",
                (STALE_MIN, RECLAIM_MIN),
            )
            await conn.execute(
                "update app.resident_pushes set push_state = 'skipped' where created_at <= now() - make_interval(mins => %s)"
                " and (push_state is null or (push_state = 'sending' and coalesce(pushed_at, created_at) < now() - make_interval(mins => %s)))",
                (STALE_MIN, RECLAIM_MIN),
            )
        nids = [int(r["id"]) for r in await (await conn.execute(CLAIM_N, params)).fetchall()]
        pids = [int(r["id"]) for r in await (await conn.execute(CLAIM_R, params)).fetchall()]
    if not nids and not pids:
        return {"enabled": True, "claimed": 0, "sent": 0}
    msgs: list[dict[str, Any]] = []
    owner: dict[int, list[tuple[str, int]]] = {}
    try:
        async with db.tx() as conn:
            staff = await (await conn.execute(STAFF_SQL, (nids,))).fetchall() if nids else []
            res = await (await conn.execute(RESIDENT_SQL, (pids,))).fetchall() if pids else []
        for row in staff:
            pl = staff_payload(row, row["to_role"])
            ttl = 900 if row["kind"] == "shift_start" else 3600
            msgs.append({**row, "payload": pl, "urgency": urgency_of(row["kind"], row.get("urgency") == "urgent"), "ttl": ttl})
            owner.setdefault(int(row["sid"]), []).append(("n", int(row["id"])))
        for row in res:
            msgs.append({**row, "payload": resident_payload(row["public_code"], row["open_path"], row["kind"]), "urgency": "normal", "ttl": 24 * 3600})
            owner.setdefault(int(row["sid"]), []).append(("r", int(row["id"])))
        results = await send_messages(msgs, k, deadline)
    except Exception as e:  # noqa: BLE001  보내다 깨지면 선점을 풀어 cron 이 다시 하게 한다
        log.warning("push dispatch failed: %s", type(e).__name__)
        async with db.tx() as conn:
            await conn.execute("update app.notifications set push_state = null where id = any(%s) and push_state = 'sending'", (nids,))
            await conn.execute("update app.resident_pushes set push_state = null where id = any(%s) and push_state = 'sending'", (pids,))
        raise
    tried_n = {i for (t, i) in (x for v in owner.values() for x in v) if t == "n"}
    tried_r = {i for (t, i) in (x for v in owner.values() for x in v) if t == "r"}
    async with db.tx() as conn:
        stats = await apply_results(conn, results)
        await conn.execute(
            "update app.notifications set push_state = case when id = any(%s) then 'done' else 'skipped' end, pushed_at = now() where id = any(%s)",
            (list(tried_n), nids),
        )
        await conn.execute(
            "update app.resident_pushes set push_state = case when id = any(%s) then 'done' else 'skipped' end, pushed_at = now() where id = any(%s)",
            (list(tried_r), pids),
        )
    return {"enabled": True, "claimed": len(nids) + len(pids), "devices": len(results), "sent": stats["ok"], "gone": stats["gone"], "failed": stats["fail"], "transient": stats["transient"]}


async def push_now(report_ids: Iterable[UUID | str]) -> None:
    """커밋 뒤 같은 요청 안에서 최대 4초 발송. 무슨 일이 있어도 예외를 밖으로 내지 않는다(응답을 막지 않음)."""
    try:
        ids = [x for x in report_ids if x]
        if not ids or not await enabled():
            return
        await asyncio.wait_for(dispatch(ids, budget_s=IMMEDIATE_BUDGET_S - 0.3), timeout=IMMEDIATE_BUDGET_S + 2)
    except Exception as e:  # noqa: BLE001
        log.warning("push_now skipped: %s", type(e).__name__)


async def send_to_user(user_id: UUID, role: str = "duty") -> dict[str, int]:
    """시험 알림: 내 기기 전부에 한 번."""
    async with db.tx() as conn:
        devs = await (await conn.execute("select id as sid, endpoint, p256dh, auth from app.push_subscriptions where user_id = %s", (user_id,))).fetchall()
    if not devs or not await enabled():
        return {"devices": len(devs), "sent": 0}
    k = keys()
    assert k is not None
    pl = test_payload(role)
    results = await send_messages([{**d, "payload": pl, "urgency": "normal", "ttl": 600} for d in devs], k)
    async with db.tx() as conn:
        stats = await apply_results(conn, results)
    return {"devices": len(devs), "sent": stats["ok"]}


def now_utc() -> datetime:
    return datetime.now(UTC)
