"""운영 상태(수집·예약 작업·AI 모드와 비용). ops 전용."""
from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Request

from app.core import appsettings, db
from app.core.areas import AREA_ORDER, is_visible, known_visible, known_visible_strict, visible_ids
from app.core.auth import Principal, require_roles
from app.core.errors import ApiError
from app.core.http import PRIVATE_NO_STORE, iso, json_response
from app.core.ratelimit import blocked_mem_count
from app.domain.reports import view

router = APIRouter()
HTTP_WINDOW_MIN = 15  # 최근 내부 호출(pg_net) 응답을 보는 구간(분). 헬스(health.py)와 같은 값을 쓴다

# 소스별 '오래됨' 기준(분). 서울 인구 5분 주기라 10분, 통합 30분 주기라 45분, 센서는 파일 자료.
STALE_MIN = {"ppltn": 10, "citydata": 45, "sdot": None, "kma": 240}


def freshness(source: str, last_fetched: datetime | None, fail_streak: int, data_mode: str, now: datetime) -> str:
    if last_fetched is None:
        return "stale" if source == "sdot" else "missing"
    if source == "sdot":
        return "stale"
    if data_mode == "replay":
        return "replay"
    limit = STALE_MIN.get(source) or 10
    if fail_streak >= 2 or now - last_fetched > timedelta(minutes=limit):
        return "stale"
    return "fresh"


def ai_mode(settings_ai: dict[str, Any]) -> str:
    m = os.environ.get("AI_MODE") or settings_ai.get("mode", "mock")
    return m if m in ("live", "recorded", "mock", "fail") else "off"


@router.get("/api/v1/ops/status")
async def get_ops_status(request: Request, p: Principal = require_roles("ops")):
    s = await appsettings.load_all()
    data_mode = os.environ.get("DATA_MODE") or s.get("data_mode") or "live"
    now = datetime.now(UTC)
    async with db.tx() as conn:
        cur = await conn.execute("select source, area_id, last_fetched_at, last_data_time, fail_streak from app.collector_state")
        states = {(r["source"], r["area_id"]): r for r in await cur.fetchall()}
        # 수집 상태 표는 서울시 실시간 장소를 직접 부르는 상권만(새 6곳은 빌려 쓰거나 평소 패턴이라 수집 줄이 없다 → '자료 없음'으로 뜨지 않게).
        shown = await visible_ids()
        cur = await conn.execute(
            "select id from app.areas where id = any(%s) and citydata_area_nm is not null order by array_position(%s::text[], id) nulls last, id",
            (shown, AREA_ORDER),
        )
        areas = [r["id"] for r in await cur.fetchall()]
        cur = await conn.execute("select job, last_run_at, last_status from app.cron_status()")
        cron = [{"job": r["job"], "last_run_at": iso(r["last_run_at"]), "last_status": r["last_status"]} for r in await cur.fetchall()]
        # 예약 호출의 HTTP 결과(R1R-06): 작업이 SQL 로는 succeeded 여도 호출이 401 이면 헬스는 stale 이다. 같은 값을 운영 화면용으로 더한다.
        # 0108 적용 전 DB(app.cron_health 없음)에서는 이 키만 빠진다(savepoint 로 이 조회의 실패가 트랜잭션을 깨지 않게 한다).
        cron_http: dict[str, Any] | None = None
        await conn.execute("savepoint ops_cron_health")
        try:
            cur = await conn.execute("select http_total, http_ok, purge_failed from app.cron_health(%s)", (HTTP_WINDOW_MIN,))
            h = await cur.fetchone() or {}
            cron_http = {"window_min": HTTP_WINDOW_MIN, "total": int(h.get("http_total") or 0), "ok": int(h.get("http_ok") or 0), "purge_failed": bool(h.get("purge_failed"))}
            await conn.execute("release savepoint ops_cron_health")
        except Exception:  # noqa: BLE001  함수 없음 등
            await conn.execute("rollback to savepoint ops_cron_health")
        cur = await conn.execute(
            "select count(*)::int as calls, coalesce(sum(cost_usd), 0)::float as cost,"
            " count(*) filter (where cache_hit)::int as hits, count(*) filter (where not ok)::int as fallback"
            " from app.ai_calls where env = 'prod'"  # 시험(ci·dev) 호출은 빼고 운영 호출만 센다(일일 상한도 prod 기준)
            " and created_at >= date_trunc('day', now() at time zone 'Asia/Seoul') at time zone 'Asia/Seoul'"
        )
        ai = await cur.fetchone() or {}
    collector: list[dict[str, Any]] = []
    for source in ("ppltn", "citydata"):
        for aid in areas:
            st = states.get((source, aid))
            lf = st["last_fetched_at"] if st else None
            collector.append({
                "source": source, "area_id": aid, "last_fetched_at": iso(lf), "last_data_time": iso(st["last_data_time"]) if st else None,
                "freshness": freshness(source, lf, st["fail_streak"] if st else 0, data_mode, now), "fail_streak": st["fail_streak"] if st else 0,
            })
    for source in ("sdot", "kma"):
        st = states.get((source, "-"))
        lf = st["last_fetched_at"] if st else None
        collector.append({
            "source": source, "area_id": None, "last_fetched_at": iso(lf), "last_data_time": iso(st["last_data_time"]) if st else None,
            "freshness": freshness(source, lf, st["fail_streak"] if st else 0, data_mode, now), "fail_streak": st["fail_streak"] if st else 0,
        })
    budget = s.get("ai_budget") or {}
    cap = float(budget.get("prod_daily_cap_usd", 0.5))
    env_cap = os.environ.get("AI_DAILY_CAP_USD")
    if env_cap:
        cap = min(cap, float(env_cap))
    rl = s.get("rate_limit") or {}
    body = {
        "collector": collector,
        "cron": cron,
        "ai": {
            "mode": ai_mode(s.get("ai") or {}), "today_calls": ai.get("calls", 0), "today_cost_usd": round(float(ai.get("cost", 0)), 6),
            "cap_usd": cap, "cache_hits_today": ai.get("hits", 0), "fallback_today": ai.get("fallback", 0),
        },
        "rate_limit": {"profile": rl.get("profile", "normal") if rl.get("profile") in ("normal", "demo") else "normal", "blocked_10m": blocked_mem_count()},
        "demo_mode": bool((s.get("demo") or {}).get("enabled")),
        "poll_scale": min(max(float((s.get("poll") or {}).get("scale", 1)), 1), 5),
        "server_time": iso(now),
    }
    if cron_http is not None:
        body["cron_http"] = cron_http
    return json_response(body, cache=PRIVATE_NO_STORE)


# ---- 현황 요약(단톡방에 붙여 넣기) ---------------------------------------------
WEEK_KO = "월화수목금토일"
KST = timezone(timedelta(hours=9))
BRIEF_MAX = 600


def night_start(now: datetime) -> datetime:
    """가장 최근 18:00(KST). 18시 뒤면 오늘 18:00, 그 전(06시 전 새벽 포함)이면 어제 18:00."""
    k = now.astimezone(KST)
    start = k.replace(hour=18, minute=0, second=0, microsecond=0)
    if k < start:
        start -= timedelta(days=1)
    return start.astimezone(UTC)


def _hm(t: datetime) -> str:
    return t.astimezone(KST).strftime("%H:%M")


def brief_text(now: datetime, since: datetime, counts: dict[str, int], duty_parts: list[str], levels: dict[str, int] | None, url: str) -> str:
    k = now.astimezone(KST)
    s = since.astimezone(KST)
    since_label = ("" if s.date() == k.date() else "어제 ") + s.strftime("%H:%M")
    lines = [
        f"달빛신호등 운영 현황 · {k.month}/{k.day}({WEEK_KO[k.weekday()]}) {k.strftime('%H:%M')}",
        f"{since_label}부터 민원 {counts['total']}건 · 처리 {counts['done']} · 대기 {counts['waiting']} · 기한 지남 {counts['overdue']}",
        "지금 상생지원단 · " + (" · ".join(duty_parts) if duty_parts else "근무표 없음(상생지원단 전원에게 알림)"),
    ]
    if levels is None:
        lines.append("신호 · 자료 없음")
    else:
        sig = [f"{name} {levels[key]}구역" for key, name in (("red", "빨강"), ("yellow", "노랑")) if levels.get(key)]
        lines.append("신호 · " + (" · ".join(sig) if sig else "모두 초록"))
    tail = f"자세히 보기 {url}"
    text = "\n".join(lines + [tail])
    if len(text) > BRIEF_MAX:  # 당번 줄을 줄인다(상권이 많을 때)
        room = BRIEF_MAX - (len(text) - len(lines[2])) - 1
        lines[2] = lines[2][: max(room, 10)] + "…"
        text = "\n".join(lines + [tail])
    return text[:BRIEF_MAX]


@router.get("/api/v1/ops/brief")
async def get_ops_brief(request: Request, area_id: str = "all", p: Principal = require_roles("ops", "gu")):
    if area_id != "all" and not await is_visible(area_id):
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "area_id", "reason": "invalid_value"}])
    if area_id != "all" and area_id not in (p.area_ids or []):
        raise ApiError(403, "FORBIDDEN", "맡은 상권이 아니에요.")
    if area_id != "all":
        scope = [area_id]
    else:  # 맡은 상권이 비면 운영만 전체, 자치구는 아무것도 안 본다(L02)
        scope = await known_visible(p.area_ids) if p.role == "ops" else await known_visible_strict(p.area_ids)
    now = datetime.now(UTC)
    since = night_start(now)
    k = now.astimezone(KST)
    night_date = (k - timedelta(days=1)).date() if k.hour < 6 else k.date()
    async with db.tx() as conn:
        cur = await conn.execute(
            "select count(*)::int as total,"
            " count(*) filter (where v.effective_status in ('replied','escalated'))::int as done,"
            " count(*) filter (where v.effective_status in ('received','assigned','acked','resolved'))::int as waiting,"
            " count(*) filter (where v.effective_status in ('received','assigned','acked','resolved') and"
            "   ((r.acked_at is null and v.eff_now > r.ack_due_at) or (r.resolved_at is null and v.eff_now > r.action_due_at)))::int as overdue"
            " from app.reports r join app.v_report_state v on v.id = r.id"
            " where r.area_id = any(%s) and r.created_at >= %s and r.archived_at is null and not r.is_sandbox and not r.is_synthetic"
            " and not r.is_test and r.status <> 'hidden'" + view.qa_hide_sql(p),
            (scope, since),
        )
        counts = await cur.fetchone() or {"total": 0, "done": 0, "waiting": 0, "overdue": 0}
        cur = await conn.execute(
            "select a.id, a.name, app.roster_used(a.id, %s) as used, pu.display_name as user_name, d.starts_at, d.ends_at"
            " from app.areas a left join lateral (select * from app.duty_roster x where x.area_id = a.id and x.starts_at <= %s and x.ends_at > %s"
            "   order by x.starts_at desc limit 1) d on true left join app.profiles pu on pu.user_id = d.user_id"
            " where a.id = any(%s) order by array_position(%s::text[], a.id)",
            (now, now, now, scope, AREA_ORDER),
        )
        duty_parts: list[str] = []
        for a in await cur.fetchall():
            if not a["used"]:
                continue
            duty_parts.append(f"{a['name']} {a['user_name']}({_hm(a['starts_at'])}~{_hm(a['ends_at'])})" if a["user_name"] else f"{a['name']} 비어 있음")
        # 신호: 지금 시각 칸(없으면 오늘 밤 가장 높은 단계), 구역마다 실시간 계산이 있으면 그것을
        cur = await conn.execute(
            "select distinct on (s.zone_id) s.zone_id, s.level::text as level from app.signals s"
            " where s.area_id = any(%s) and s.target_date = %s and (s.hour = %s or not exists (select 1 from app.signals y"
            "   where y.area_id = s.area_id and y.target_date = s.target_date and y.hour = %s))"
            " order by s.zone_id, (s.hour = %s) desc, (s.run = 'live') desc, s.level desc, s.computed_at desc",
            (scope, night_date, k.hour, k.hour, k.hour),
        )
        sig = await cur.fetchall()
    levels = None
    if sig:
        levels = {"red": sum(1 for x in sig if x["level"] == "red"), "yellow": sum(1 for x in sig if x["level"] == "yellow")}
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    url = (f"https://{host}" if host.endswith(".vercel.app") else str(request.base_url).rstrip("/")) + "/ops"
    text = brief_text(now, since, counts, duty_parts, levels, url)
    return json_response({"text": text, "url": url, "generated_at": iso(now)}, cache=PRIVATE_NO_STORE)
