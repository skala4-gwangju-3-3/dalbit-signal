"""지표(처리율·24시간 안 회신·분포·경보). duty·ops·gu."""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Query, Request

from app.core import appsettings, db
from app.core.areas import is_visible
from app.core.auth import Principal, require_roles
from app.core.errors import ApiError
from app.core.http import PRIVATE_NO_STORE, iso, json_response
from app.domain.metrics import narrative
from app.domain.reports.view import QA_HIDE_SQL

router = APIRouter()
_AREA_RE = re.compile(r"[a-z0-9-]+")
CATEGORIES = ["noise", "trash", "passage", "smoking", "outdoor_area", "safety", "other"]

BASE_WHERE = (
    " where r.archived_at is null and not r.is_sandbox and not r.is_test and r.status <> 'hidden'"
    " and r.created_at >= %s and r.created_at < %s and (%s or not r.is_synthetic)"
)

MAX_RANGE_DAYS = 31  # 한 번에 집계하는 기간 상한(넘으면 422): 아주 긴 기간 요청이 DB 집계·새 기간마다 AI 문장을 끌어내지 못하게

HOTSPOT_DAYS = 7
HOTSPOT_MIN = 3
HOTSPOT_SQL = (
    "select r.zone_id, z.name as zone_name, r.category::text as category, count(*)::int as count"
    " from app.reports r join app.zones z on z.id = r.zone_id" + BASE_WHERE + " and r.created_at >= %s"
    f" group by 1, 2, 3 having count(*) >= {HOTSPOT_MIN} order by count desc, r.zone_id limit 5"
)

SUMMARY_SQL = """
select count(*)::int as received,
  count(*) filter (where r.resolved_at is not null)::int as processed_num,
  count(*) filter (where r.acked_at is not null or r.ack_due_at < now())::int as ack_den,
  count(*) filter (where r.acked_at is not null and r.acked_at <= r.ack_due_at)::int as ack_num,
  count(*) filter (where r.resolved_at is not null or r.action_due_at < now())::int as action_den,
  count(*) filter (where r.resolved_at is not null and r.resolved_at <= r.action_due_at)::int as action_num,
  count(*) filter (where r.replied_at is not null or r.reply_due_at < now())::int as reply_den,
  count(*) filter (where r.replied_at is not null and r.replied_at <= r.reply_due_at)::int as reply_num,
  count(*) filter (where r.status = 'escalated')::int as escalated,
  count(*) filter (where r.is_synthetic)::int as synthetic_count,
  count(r.replied_at)::int as first_reply_n,
  percentile_cont(0.5) within group (order by extract(epoch from (r.replied_at - r.created_at)) / 60.0) filter (where r.replied_at is not null) as p50,
  percentile_cont(0.9) within group (order by extract(epoch from (r.replied_at - r.created_at)) / 60.0) filter (where r.replied_at is not null) as p90
from app.reports r
""" + BASE_WHERE


async def compute_summary(conn: Any, frm: datetime, to: datetime, include_synthetic: bool, hide_qa: bool = False, area: str | None = None) -> dict[str, Any]:
    prm = (frm, to, include_synthetic)
    # 상권 조건: 라우터가 상권 id를 확인한 뒤에만 넘기므로(영문 소문자·숫자·하이픈) 문장에 바로 넣어도 안전하다.
    if area is not None and not _AREA_RE.fullmatch(area):
        raise ValueError("bad area")
    area_sql = f" and r.area_id = '{area}'" if area else ""
    bw = BASE_WHERE + area_sql + (QA_HIDE_SQL if hide_qa else "")  # 둘러보기: [QA시험] 신고 제외
    cur = await conn.execute(SUMMARY_SQL.replace(BASE_WHERE, bw), prm)
    a = await cur.fetchone()
    cur = await conn.execute("select r.status::text as k, count(*)::int as n from app.reports r" + bw + " group by 1", prm)
    by_status = {x["k"]: x["n"] for x in await cur.fetchall()}
    cur = await conn.execute("select r.category::text as k, count(*)::int as n from app.reports r" + bw + " group by 1", prm)
    cats = {x["k"]: x["n"] for x in await cur.fetchall()}
    cur = await conn.execute(
        "select extract(hour from r.created_at at time zone 'Asia/Seoul')::int as h, count(*)::int as n from app.reports r" + bw + " group by 1", prm
    )
    hours = {x["h"]: x["n"] for x in await cur.fetchall()}
    # 반복 지점(계약): 같은 구역·같은 유형이 최근 7일(기간 끝 기준) 안 3건 이상, 많은 순 최대 5곳. 없으면 빈 목록.
    cur = await conn.execute(HOTSPOT_SQL.replace(BASE_WHERE, bw), (*prm, max(frm, to - timedelta(days=HOTSPOT_DAYS))))
    hotspots = await cur.fetchall()
    zs = await appsettings.get("zone_alert", {}) or {}
    cur = await conn.execute(
        "select r.zone_id, count(*)::int as count_10m from app.reports r where r.created_at > now() - make_interval(mins => %s)"
        " and r.archived_at is null and not r.is_sandbox and not r.is_synthetic and not r.is_test"
        + area_sql + (QA_HIDE_SQL if hide_qa else "") + " group by 1 having count(*) >= %s",
        (int(zs.get("window_min", 10)), int(zs.get("threshold", 100))),
    )
    alerts = [{**x, "threshold": int(zs.get("threshold", 100))} for x in await cur.fetchall()]
    cur = await conn.execute(
        "select count(*)::int as den, count(*) filter (where done_at is not null)::int as num from app.actions where target_date >= %s and target_date <= %s"
        + (f" and zone_id in (select id from app.zones where area_id = '{area}')" if area else ""),
        # 끝 시각은 배타라 '끝 날 다음 날 0시'가 오면 그 날의 할 일은 기간 밖이다 → 끝 직전 순간의 KST 날짜까지만
        ((frm.astimezone(UTC) + timedelta(hours=9)).date(), (to.astimezone(UTC) - timedelta(microseconds=1) + timedelta(hours=9)).date()),
    )
    act = await cur.fetchone() or {"den": 0, "num": 0}
    assert a is not None
    return {
        "from": iso(frm), "to": iso(to), "include_synthetic": include_synthetic, "received": a["received"], "by_status": by_status,
        "processed": {"num": a["processed_num"], "den": a["received"]},
        "ack_on_time": {"num": a["ack_num"], "den": a["ack_den"]},
        "action_on_time": {"num": a["action_num"], "den": a["action_den"]},
        "reply_within_24h": {"num": a["reply_num"], "den": a["reply_den"]},
        "first_reply_min": {"p50": round(float(a["p50"]), 1) if a["p50"] is not None else None,
                            "p90": round(float(a["p90"]), 1) if a["p90"] is not None else None, "n": a["first_reply_n"]},
        "escalated": a["escalated"],
        "by_category": [{"category": c, "count": cats.get(c, 0)} for c in CATEGORIES],
        "by_hour": [{"hour": h, "count": hours.get(h, 0)} for h in range(24)],
        "hotspots": hotspots, "zone_alerts": alerts, "action_completion": {"num": act["num"], "den": act["den"]},
        "synthetic_count": a["synthetic_count"], "generated_at": iso(datetime.now(UTC)),
    }


@router.get("/api/v1/metrics/summary")
async def get_metrics_summary(
    request: Request, from_: datetime | None = Query(default=None, alias="from"), to: datetime | None = None,
    include_synthetic: bool = True, area: str | None = None, p: Principal = require_roles("duty", "ops", "gu"),
):
    now = datetime.now(UTC)
    if (from_ is not None and from_.tzinfo is None) or (to is not None and to.tzinfo is None):  # 시간대 없는 값과 있는 값을 빼면 TypeError(500)
        raise ApiError(422, "VALIDATION_FAILED", "시각에 시간대(+09:00 또는 Z)를 붙여 주세요.", fields=[{"field": "from" if from_ is not None and from_.tzinfo is None else "to", "reason": "invalid_value"}])
    to = to or now + timedelta(minutes=1)
    frm = from_ or (to - timedelta(days=15))
    if frm >= to or to - frm > timedelta(days=MAX_RANGE_DAYS):
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "from", "reason": "invalid_value"}])
    if area is not None:
        if not _AREA_RE.fullmatch(area) or not await is_visible(area):
            raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "area", "reason": "invalid_value"}])
        if area not in (p.area_ids or []):
            raise ApiError(403, "FORBIDDEN", "맡은 상권이 아니에요.")
    async with db.tx() as conn:
        body = await compute_summary(conn, frm, to, include_synthetic, p.read_only, area)
    return json_response(body, cache=PRIVATE_NO_STORE)


@router.get("/api/v1/metrics/report")
async def get_monthly_report(request: Request, from_: date = Query(alias="from"), to: date = Query(), p: Principal = require_roles("duty", "ops", "gu")):
    feats = await appsettings.get("features", {}) or {}
    if not feats.get("report_narrative"):
        raise ApiError(404, "NOT_FOUND", "기간 리포트 문장은 꺼져 있어요.")
    if from_ > to or (to - from_).days + 1 > MAX_RANGE_DAYS:
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "from", "reason": "invalid_value"}])
    kst = timedelta(hours=9)
    frm = datetime.combine(from_, datetime.min.time(), tzinfo=UTC) - kst
    end = datetime.combine(to + timedelta(days=1), datetime.min.time(), tzinfo=UTC) - kst
    async with db.tx() as conn:
        m = await compute_summary(conn, frm, end, True, p.read_only)
    # 문장은 DB 연결을 놓은 뒤에 만든다(AI를 기다리는 동안 연결을 잡고 있지 않는다). 실패하면 narrative는 null이고 표는 그대로 나간다.
    nar = await narrative.make(m, from_, to, allow_ai=not p.read_only)
    return json_response({"metrics": m, "narrative": nar.text, "narrative_checked": nar.checked, "control_area": None}, cache=PRIVATE_NO_STORE)
