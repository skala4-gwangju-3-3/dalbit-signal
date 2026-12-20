"""AI 파이프라인: 신고 한 건 다듬기(refine_report), 대기 건 처리(classify_pending), 회신 초안(draft_reply).

규칙
- 한 신고에 AI는 한 번만: 첫 문장이 원자적 claim(ai_attempted_at).
- AI에는 DB의 text_masked(정규화·정규식 가림을 거친 글)만 보낸다. 로그·ai_calls·report_events에는 본문을 쓰지 않는다.
- 실패·예산 초과·모드 off/fail이면 규칙 분류를 유지하고 review_reasons에 ai_unavailable.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.adapters import jev, openai
from app.adapters.jev import AiCallError, JevResult
from app.core import appsettings, db
from app.core.errors import ApiError
from app.domain.ai import breaker, budget, cache, classify, ledger
from app.domain.ai import mode as ai_mode
from app.domain.ai.intake import detect_emergency, make_summary_ko, mask_pii_regex
from app.domain.ai.templates import _PHONE_LOOSE, contains_marker, default_reply, validate_reply

log = logging.getLogger("dalbit.ai")

FOREIGN_FALLBACK_SUMMARY = "외국어 민원(번역 없음)"
RETRY_CODES = ("http_429", "http_5xx")
BREAKER_CODES = breaker.COUNTED_CODES  # provider 5xx·시간 초과만(시민 글로 만들 수 있는 스키마·검증·4xx·429 와 풀 대기는 세지 않는다)
URG_RANK = {"low": 0, "normal": 1, "urgent": 2}
# 접수 직후 요청이 취소·종료돼 claim만 찍힌 채 굳은 건(요약·분류 시각 없음)을 2분 뒤 다시 집는다. 건당 최대 2번(ai_failed 이벤트 수로 센다).
STALE_RETRY_MAX = 2
STALE_SQL = (
    "(ai_classified_at is null and coalesce(summary_ko, '') = '' and ai_attempted_at < now() - interval '2 minutes' "
    "and (select count(*) from app.report_events e where e.report_id = reports.id and e.type = 'ai_failed') < " + str(STALE_RETRY_MAX) + ")"
)
# 일시 실패(AI 쪽 사정)로 규칙 요약만 저장된 건을 2분 뒤 다시 집는다. 건당 최대 2번(해당 코드의 ai_failed 이벤트가 1~2개일 때). 판정(ai_flags)이 없는 건만.
# 그대로 두면 pii 판정이 없어 가게·둘러보기에 영구 비공개가 된다(A-02). off·no_key·schema 같은 지속 원인은 다시 집지 않는다.
TRANSIENT_CODES = ("timeout", "http_5xx", "http_429", "network", "pool_wait", "breaker", "budget", "cancelled", "internal")
TRANSIENT_RETRY_MAX = 2
_TRANSIENT_N = (
    "(select count(*) from app.report_events e where e.report_id = reports.id and e.type = 'ai_failed' and e.detail->>'code' in ("
    + ", ".join(f"'{c}'" for c in TRANSIENT_CODES) + "))"
)
# 상한은 재시도가 어떤 코드로 끝나든 지킨다: 일시 코드 1건 이상이면서 ai_failed 전체(어떤 코드든)가 2건 이하일 때만(R1R-02)
_FAILED_N = "(select count(*) from app.report_events e where e.report_id = reports.id and e.type = 'ai_failed')"
TRANSIENT_SQL = (
    "(ai_classified_at is null and ai_flags->'pii' is null and ai_source = 'rule' and ai_attempted_at < now() - interval '2 minutes' "
    "and " + _TRANSIENT_N + " between 1 and " + str(TRANSIENT_RETRY_MAX) + " and " + _FAILED_N + " <= " + str(TRANSIENT_RETRY_MAX) + ")"
)
RECLAIM_SQL = "(ai_attempted_at is null or " + STALE_SQL + " or " + TRANSIENT_SQL + ")"
PENDING_SQL = (
    "select id from app.reports where " + RECLAIM_SQL + " and created_at < now() - interval '20 seconds' "
    "and status <> 'hidden' and not is_sandbox and archived_at is null order by created_at limit %s"
)
# 직원이 이미 손댄(재배정) 신고·숨김·종결 신고는 늦게 끝난 AI 결과로 덮지 않는다(분류·긴급도·담당 필드만. 판정 값은 PARTIAL_SQL 로 저장한다)
LIVE_GUARD = (
    " and status in ('received','assigned') and not exists (select 1 from app.report_events e where e.report_id = reports.id and e.type = 'reassigned')"
)
DEFAULT_REVIEW = {"category_p_min": 0.8, "urgency_p_min": 0.7, "flag_p_min": 0.5}


@dataclass
class CallLog:
    purpose: str
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int | None = None
    ok: bool = True
    error_code: str | None = None
    cache_hit: bool = False


# ---------------------------------------------------------------- 순수 판단(평가 스크립트도 같이 쓴다)
def decide_review(res: JevResult, masked_text: str, cfg: dict[str, Any] | None = None) -> list[str]:
    """사람 확인 사유(계약 ReviewReason). 비어 있으면 자동 통과."""
    c = {**DEFAULT_REVIEW, **(cfg or {})}
    out: list[str] = []
    if res.cat_p < float(c["category_p_min"]) or res.urg_p < float(c["urgency_p_min"]):
        out.append("low_confidence")
    if res.urgency == "urgent" and not detect_emergency(masked_text):
        out.append("urgent_without_safety_word")
    fp = float(c["flag_p_min"])
    if res.manipulation_p >= fp:
        out.append("manipulation_suspected")
    if res.spam_p >= fp:
        out.append("spam_suspected")
    if res.abuse_p >= fp:
        out.append("abuse_suspected")
    if res.pii_p >= fp:
        out.append("pii_suspected")
    return out


def decide_flag(res: JevResult, cfg: dict[str, Any] | None = None) -> str | None:
    """욕설·조작·장난 의심이면 flag_reason, 아니면 None."""
    fp = float({**DEFAULT_REVIEW, **(cfg or {})}["flag_p_min"])
    for name, p in (("manipulation", res.manipulation_p), ("abuse", res.abuse_p), ("spam", res.spam_p)):
        if p >= fp:
            return name
    return None


# ---------------------------------------------------------------- 공통 도우미
async def _insert_calls(conn: Any, env: str, report_id: Any, calls: list[CallLog]) -> None:
    for c in calls:
        await conn.execute(
            "insert into app.ai_calls (purpose, provider, model, env, report_id, tokens_in, tokens_out, cost_usd, latency_ms, ok, error_code, cache_hit) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (c.purpose, c.provider, c.model, env, report_id, c.tokens_in, c.tokens_out, round(c.cost_usd, 8), c.latency_ms, c.ok, c.error_code, c.cache_hit),
        )


def _ledger(c: CallLog) -> None:
    if c.provider and c.cost_usd > 0 and not c.cache_hit:  # 검증에 걸렸어도 돈이 나간 호출은 장부에 남긴다(ok 여부와 무관)
        ledger.append(c.model, c.tokens_in, c.tokens_out, c.cost_usd)


# ---------------------------------------------------------------- Jev 분류 단계
async def _jev_step(
    row: dict[str, Any], mode: str, env: str, cfg: dict[str, Any], trigger: str, calls: list[CallLog], puts: list[tuple[bytes, str, str, str, dict[str, Any]]]
) -> tuple[JevResult | None, str | None, str | None]:
    """반환 (결과, 출처 'ai'|'cache', 실패 코드)."""
    text = row["text_masked"]
    if mode == "off":
        return None, None, "off"
    label = classify.model_label(mode)
    pv = str(cfg.get("prompt_version", "p1"))
    key = cache.make_key("classify", label, pv, text)
    if mode != "fail":
        async with db.tx() as conn:
            hit = await cache.lookup(conn, key)
        if hit is not None:
            try:
                res = JevResult.from_dict(hit)
                calls.append(CallLog("classify", "jev", label, latency_ms=0, cache_hit=True))
                return res, "cache", None
            except AiCallError:
                pass  # 깨진 캐시는 무시하고 다시 부른다
    est = jev.EST_TOKENS_IN * jev.JEV_PRICE_IN if mode == "live" else 0.0
    if mode != "fail" and not await budget.ok(env, est):
        calls.append(CallLog("classify", "jev", label, ok=False, error_code="budget"))
        return None, None, "budget"
    if breaker.is_open("jev"):
        calls.append(CallLog("classify", "jev", label, ok=False, error_code="breaker"))
        return None, None, "breaker"
    timeout = float(cfg.get("jev_timeout_s", 1.5))
    attempts = 2 if trigger == "pending" else 1
    err: AiCallError | None = None
    for i in range(attempts):
        t0 = time.perf_counter()
        try:
            res = await classify.classify(mode, text, timeout)
        except AiCallError as e:
            err = e
            tin, cost, ms = jev.usage_of(e)  # 응답은 왔지만 검증에 걸린 유료 호출이면 usage 비용을 싣는다(A-19)
            c = CallLog("classify", "jev", label, tokens_in=tin, cost_usd=cost if mode == "live" else 0.0, ok=False, error_code=e.code,
                        latency_ms=ms if ms is not None else int((time.perf_counter() - t0) * 1000))
            calls.append(c)
            _ledger(c)
            if e.code in BREAKER_CODES or mode == "fail":
                breaker.record_failure("jev")
            if i + 1 < attempts and e.code in RETRY_CODES:
                await asyncio.sleep(2.0)
                continue
            break
        breaker.record_success("jev")
        cost = jev.cost_usd(res.tokens_in) if mode == "live" else 0.0
        c = CallLog("classify", "jev", res.model, tokens_in=res.tokens_in, cost_usd=cost, latency_ms=res.latency_ms)
        calls.append(c)
        _ledger(c)
        puts.append((key, "classify", label, pv, res.to_dict()))
        return res, "ai", None
    return None, None, err.code if err else "unknown"


def _paid_failure(purpose: str, model: str, e: AiCallError, t0: float) -> CallLog:
    """실패한 호출의 기록. 응답이 왔다가 검증에 걸린 유료 호출이면 usage 비용을 싣는다."""
    tin, tout, cost, ms = openai.usage_of(e)
    return CallLog(purpose, "openai", model, tokens_in=tin, tokens_out=tout, cost_usd=cost, ok=False, error_code=e.code,
                   latency_ms=ms if ms is not None else int((time.perf_counter() - t0) * 1000))


_URL_RE = re.compile(r"https?://|www\.|[a-z0-9-]+\.(?:com|net|org|kr|io|co|me|xyz|info|biz|app|dev)\b", re.IGNORECASE)
_BRACKET_RE = re.compile(r"[<>]|\[(?!전화번호|주민번호|이메일|차량번호|계좌번호)[^\]]*\]")


def check_summary(text: str) -> str | None:
    """외국어 요약(직원 화면에 그대로 보인다)의 출력 검사. 문제가 있으면 사유 코드, 없으면 None."""
    t = text or ""
    if not t.strip() or len(t) > 120:
        return "length"
    if _BRACKET_RE.search(t):
        return "markup"
    if _URL_RE.search(t):
        return "url"
    if mask_pii_regex(t)[1] or _PHONE_LOOSE.search(t):
        return "pii"
    if contains_marker(t):
        return "marker"
    return None


# ---------------------------------------------------------------- 외국어 요약 단계
async def _summary_step(
    row: dict[str, Any], mode: str, env: str, cfg: dict[str, Any], calls: list[CallLog], puts: list[tuple[bytes, str, str, str, dict[str, Any]]]
) -> str | None:
    """외국어 신고의 한국어 요약. 실패하면 None."""
    text, lang = row["text_masked"], row["lang"]
    if mode in ("off", "fail"):
        return None
    model = openai.writer_model() if mode == "live" else classify.model_label(mode)
    pv = str(cfg.get("prompt_version", "p1"))
    key = cache.make_key("summary", model, pv, text)
    async with db.tx() as conn:
        hit = await cache.lookup(conn, key)
    if hit and isinstance(hit.get("summary_ko"), str):
        calls.append(CallLog("summary", "openai", model, latency_ms=0, cache_hit=True))
        return str(hit["summary_ko"])
    if not await budget.ok(env, openai.EST_COST_SUMMARY if mode == "live" else 0.0):
        calls.append(CallLog("summary", "openai", model, ok=False, error_code="budget"))
        return None
    if breaker.is_open("luna"):
        calls.append(CallLog("summary", "openai", model, ok=False, error_code="breaker"))
        return None
    for _attempt in range(2):  # 3초, 1회 재시도
        t0 = time.perf_counter()
        try:
            out = await classify.summarize_foreign(mode, text, lang, float(cfg.get("luna_summary_timeout_s", 3.0)))
        except AiCallError as e:
            c = _paid_failure("summary", model, e, t0)
            calls.append(c)
            _ledger(c)
            if e.code in BREAKER_CODES:
                breaker.record_failure("luna")
            if e.code in ("no_key", "http_4xx", "schema"):
                return None
            continue
        breaker.record_success("luna")
        why = check_summary(out.summary_ko)
        c = CallLog("summary", "openai", out.model, tokens_in=out.tokens_in, tokens_out=out.tokens_out, cost_usd=out.cost_usd, latency_ms=out.latency_ms,
                    ok=why is None, error_code=None if why is None else "validator")
        calls.append(c)
        _ledger(c)
        if why is not None:
            log.warning("foreign summary rejected: %s", why)  # 요약 글은 로그에 남기지 않는다
            return None
        puts.append((key, "summary", model, pv, {"summary_ko": out.summary_ko}))
        return out.summary_ko
    return None


# ---------------------------------------------------------------- 묶기
async def _group(conn: Any, row: dict[str, Any], new_category: str, window_min: int) -> int:
    """같은 구역·같은 유형 열린 신고와 묶는다. 반환: 묶인 건수(자신 제외, 0이면 변화 없음)."""
    rid = row["id"]
    changed = new_category != row["category"]
    if changed:  # 유형이 바뀌면 이전 묶음에서 빠진다(자신이 대표였으면 구성원도 풀어 준다)
        await conn.execute("update app.reports set group_id = null, updated_at = now(), version = version + 1 where group_id = %s", (rid,))
        if row["group_id"] is not None:
            await conn.execute("update app.reports set group_id = null where id = %s", (rid,))
    elif row["group_id"] is not None:
        return 0
    cur = await conn.execute(
        "select id, created_at, group_id from app.reports "
        "where zone_id = %s and category = %s::app.category and id <> %s and status in ('received','assigned','acked') "
        "and archived_at is null and not is_sandbox and is_test = %s and abs(extract(epoch from created_at - %s)) <= %s "
        # 시연 신고·합성 신고와는 묶지 않는다: 묶이면 회신이 시연 신고에 번져 시연(+20h 경고·되돌리기)이 깨진다(운영 시험에서 재현)
        "and not is_demo_case and not is_synthetic "
        "order by created_at, id limit 20",
        (row["zone_id"], new_category, rid, row["is_test"], row["created_at"], window_min * 60),
    )
    cands = await cur.fetchall()
    if not cands:
        return 0
    first = cands[0]
    if (first["created_at"], str(first["id"])) <= (row["created_at"], str(rid)):
        root = first["group_id"] or first["id"]
        await conn.execute("update app.reports set group_id = %s, updated_at = now(), version = version + 1 where id = %s", (root, rid))
        await conn.execute(
            "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'grouped', 'system', %s)",
            (rid, Jsonb({"role": "member", "group_size": len(cands) + 1})),
        )
        return 1
    members = [c["id"] for c in cands if c["group_id"] is None]
    for m in members:
        await conn.execute("update app.reports set group_id = %s, updated_at = now(), version = version + 1 where id = %s", (rid, m))
        await conn.execute(
            "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'grouped', 'system', %s)",
            (m, Jsonb({"role": "member", "group_size": len(cands) + 1})),
        )
    if members:
        await conn.execute(
            "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'grouped', 'system', %s)",
            (rid, Jsonb({"role": "representative", "group_size": len(members) + 1})),
        )
    return len(members)


# ---------------------------------------------------------------- refine_report
async def refine_report(report_id: Any, trigger: str = "request") -> dict[str, Any]:
    t0 = time.perf_counter()
    async with db.tx() as conn:
        # 처음 시도하거나, 이전 시도가 결과 없이 굳은 건(STALE_SQL)만 claim 한다. 굳은 건을 다시 잡을 때는 ai_failed(stale_claim)를 남겨 횟수를 센다.
        cur = await conn.execute(
            "select ai_attempted_at is not null as had, ai_classified_at is null and coalesce(summary_ko, '') = '' as stale from app.reports where id = %s for update", (report_id,)
        )
        prev = await cur.fetchone()
        cur = await conn.execute(
            "update app.reports set ai_attempted_at = now() where id = %s and " + RECLAIM_SQL + " "
            "returning id, text_masked, lang, category::text as category, urgency::text as urgency, zone_id, created_at, is_test, group_id",
            (report_id,),
        )
        row = await cur.fetchone()
        if row is not None and prev is not None and prev["had"] and prev["stale"]:  # 규칙 요약이 있는 일시 실패 재시도(TRANSIENT_SQL)는 굳은 건이 아니라 세지 않는다
            await conn.execute(
                "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'ai_failed', 'system', %s)",
                (row["id"], Jsonb({"code": "stale_claim", "reasons": []})),
            )
    if row is None:
        return {"status": "already"}
    try:
        return await _refine_claimed(row, trigger, t0)
    except asyncio.CancelledError:
        # 접수 응답의 5초 제한이 작업을 취소하면 여기로 온다. claim 만 남기면 영영 분류되지 않으므로 규칙 결과로 대체 저장한 뒤 취소를 그대로 전한다.
        log.warning("refine_report cancelled report=%s", report_id)
        try:
            await asyncio.shield(_fallback_after_error(row, "cancelled", t0))
        except BaseException:  # noqa: BLE001 - 대체 저장이 실패해도 취소는 전한다(굳은 건은 classify_pending이 다시 집는다)
            log.exception("fallback save after cancel failed report=%s", report_id)
        raise
    except Exception:
        log.exception("refine_report failed report=%s", report_id)  # 본문은 로그에 없다
        try:
            await _fallback_after_error(row, "internal", t0)
        except Exception:
            log.exception("fallback save failed report=%s", report_id)
        return {"status": "fallback", "ai_source": "rule", "latency_ms": int((time.perf_counter() - t0) * 1000)}


async def _fallback_after_error(row: dict[str, Any], code: str, t0: float) -> None:
    summary = FOREIGN_FALLBACK_SUMMARY if row["lang"] != "ko" else make_summary_ko(row["text_masked"])
    await _save_fallback(row, ai_mode.get_env(), code, [], [summary], t0)


async def _refine_claimed(row: dict[str, Any], trigger: str, t0: float) -> dict[str, Any]:
    mode = await ai_mode.get_mode()
    env = ai_mode.get_env()
    cfg = await appsettings.get("ai", {}) or {}
    review_cfg = await appsettings.get("ai_review", {}) or {}
    group_cfg = await appsettings.get("grouping", {}) or {}
    foreign = row["lang"] != "ko"
    calls: list[CallLog] = []
    puts: list[tuple[bytes, str, str, str, dict[str, Any]]] = []

    if foreign:
        (res, src, err), fsum = await asyncio.gather(
            _jev_step(row, mode, env, cfg, trigger, calls, puts), _summary_step(row, mode, env, cfg, calls, puts)
        )
        summary = fsum or FOREIGN_FALLBACK_SUMMARY
    else:
        res, src, err = await _jev_step(row, mode, env, cfg, trigger, calls, puts)
        fsum = None
        summary = make_summary_ko(row["text_masked"])
    elapsed = int((time.perf_counter() - t0) * 1000)
    if res is None:
        reasons = ["ai_unavailable"] + (["foreign_language"] if foreign and not fsum else [])
        await _save_fallback(row, env, err or "unknown", calls, [summary], t0, reasons=reasons, puts=puts)
        return {"status": "skipped" if mode == "off" else "fallback", "ai_source": "rule", "latency_ms": elapsed}

    reasons = decide_review(res, row["text_masked"], review_cfg)
    # 안전 낱말이 든 글은 AI가 긴급도를 내리지 못한다(올리는 쪽은 decide_review 가 검토 표시). 규칙 값을 지키고 사람이 보게 한다.
    urgency_floor = detect_emergency(row["text_masked"]) and URG_RANK[res.urgency] < URG_RANK.get(row["urgency"], 1)
    if urgency_floor:
        res = replace(res, urgency=row["urgency"])
        if "low_confidence" not in reasons:
            reasons.append("low_confidence")
    if foreign and not fsum:
        reasons.append("foreign_language")
    flag = decide_flag(res, review_cfg)
    changed_cat, changed_urg = res.category != row["category"], res.urgency != row["urgency"]
    needs_review = bool(reasons)
    sql = (
        "update app.reports set category = %s::app.category, urgency = %s::app.urgency, ai_source = %s::app.ai_source, ai_model = %s, "
        "ai_confidence = %s, ai_cat_p = %s, ai_urg_p = %s, ai_flags = %s, ai_classified_at = now(), ai_latency_ms = %s, "
        # 대체 저장이 남긴 AI 쪽 사유(ai_unavailable·그때 붙인 foreign_language)는 성공하면 지운다. 이번 판정 사유만 다시 넣고,
        # 그 사유가 없고 지울 사유뿐이었다면 확인 필요도 내린다(직원은 needs_review 를 false 로만 바꾸므로 직원 값은 영향 없음).
        "needs_review = %s or (needs_review and not (review_reasons @> array['ai_unavailable']::text[] and cardinality(array_remove(array_remove(review_reasons, 'ai_unavailable'), 'foreign_language')) = 0)), "
        "review_reasons = (select coalesce(array_agg(distinct x), '{}') from unnest((case when review_reasons @> array['ai_unavailable']::text[] then array_remove(array_remove(review_reasons, 'ai_unavailable'), 'foreign_language') else review_reasons end) || %s::text[]) x), "
        "is_flagged = is_flagged or %s, flag_reason = coalesce(%s, flag_reason), "
        # 요약은 claim 때 읽은 글로 만들었다. 그 사이 수동 가림으로 글이 바뀌었으면 가림이 다시 만든 요약을 지킨다(A-05)
        "summary_ko = case when text_masked = %s then %s else summary_ko end, version = version + 1, updated_at = now()"
    )
    params: list[Any] = [
        res.category, res.urgency, src, res.model, res.cat_p, res.cat_p, res.urg_p,
        Jsonb({"manipulation": res.manipulation_p, "abuse": res.abuse_p, "pii": res.pii_p, "spam": res.spam_p}),
        elapsed, needs_review, reasons, flag is not None, flag, row["text_masked"], summary,
    ]
    if changed_urg:
        sql += ", ack_due_at = (app.due_times(created_at, %s::app.urgency)).ack_due, action_due_at = (app.due_times(created_at, %s::app.urgency)).action_due, reply_due_at = (app.due_times(created_at, %s::app.urgency)).reply_due"
        params += [res.urgency] * 3
    sql += " where id = %s" + LIVE_GUARD
    params.append(row["id"])
    async with db.tx() as conn:
        cur = await conn.execute(sql, params)
        if cur.rowcount != 1:  # 그 사이 직원이 재배정·열람·숨김·처리했다 → 직원 필드(분류·긴급도·담당)는 그대로 두고, 판정 값만 저장한다(A-03)
            await _discard(conn, row, env, calls, puts, mode, src, res=res, elapsed=elapsed, summary=summary, flag=flag)
            return {"status": "discarded", "ai_source": src, "latency_ms": elapsed}
        await conn.execute(
            "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'ai_classified', 'system', %s)",
            (row["id"], Jsonb({
                "source": src, "mode": mode, "category_changed": changed_cat, "urgency_changed": changed_urg, "urgency_floor": urgency_floor,
                "cat_p": res.cat_p, "urg_p": res.urg_p, "latency_ms": elapsed, "needs_review": needs_review, "reasons": reasons,
            })),
        )
        await _group(conn, row, res.category, int(group_cfg.get("window_min", 30)))
        if needs_review:
            await conn.execute("select app.notify(%s, 'review_needed', 'duty')", (row["id"],))
        for k, purpose, model, pv, result in puts:
            await cache.put(conn, k, purpose, model, pv, result)
        await _insert_calls(conn, env, row["id"], calls)
    return {"status": "ok", "ai_source": src, "latency_ms": elapsed}


async def _discard(conn: Any, row: dict[str, Any], env: str, calls: list[CallLog], puts: list[tuple[bytes, str, str, str, dict[str, Any]]],
                   mode: str, src: str | None, res: JevResult | None = None, elapsed: int | None = None, summary: str | None = None, flag: str | None = None) -> None:
    """늦게 끝난 AI 결과에서 직원이 건드린 필드를 지킨다. 이미 쓴 호출의 비용·캐시는 남기고, 같은 건을 다시 집지 않게 분류 시각을 찍는다.

    res 가 있고 숨김 신고가 아니면 유형·긴급도·기한·검토 표시·담당은 두고 AI 판정(ai_flags·확률·모델)과 비어 있는 요약만 저장한다.
    개인정보 판정을 버리면 가게·둘러보기에 그 민원이 영구 비공개가 된다(A-03).
    flag(욕설·조작·스팸 사유)는 호출자가 트랜잭션을 열기 전에 계산해 넘긴다: 여기서 설정을 다시 읽으면 연결을 쥔 채 풀에서 둘째 연결을 기다릴 수 있다(V1-07)."""
    kept = False
    if res is not None:
        cur = await conn.execute(
            "update app.reports set ai_flags = %s, ai_model = %s, ai_confidence = %s, ai_cat_p = %s, ai_urg_p = %s, ai_latency_ms = %s, "
            "ai_classified_at = coalesce(ai_classified_at, now()), "
            # 욕설·조작·스팸 판정은 가게·둘러보기 노출을 막아야 하므로 표시만 올린다. 직원이 쓴 표시·사유는 지키고, 읽은 글이 가림으로 바뀌었으면 그 판정은 쓰지 않는다(R1R-01)
            "is_flagged = is_flagged or (%s and text_masked = %s), flag_reason = coalesce(flag_reason, case when text_masked = %s then %s end), "
            "summary_ko = case when coalesce(summary_ko, '') = '' and text_masked = %s then %s else summary_ko end, version = version + 1, updated_at = now() "
            "where id = %s and status <> 'hidden'",
            (Jsonb({"manipulation": res.manipulation_p, "abuse": res.abuse_p, "pii": res.pii_p, "spam": res.spam_p}), res.model, res.cat_p, res.cat_p, res.urg_p,
             elapsed, flag is not None, row["text_masked"], row["text_masked"], flag, row["text_masked"], summary, row["id"]),
        )
        kept = cur.rowcount == 1
    if not kept:
        await conn.execute("update app.reports set ai_classified_at = coalesce(ai_classified_at, now()) where id = %s", (row["id"],))
    await conn.execute(
        "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'ai_classified', 'system', %s)",
        (row["id"], Jsonb({"source": src, "mode": mode, "discarded": True, "reason": "superseded", "verdict_kept": kept})),
    )
    for k, purpose, model, pv, result in puts:
        await cache.put(conn, k, purpose, model, pv, result)
    await _insert_calls(conn, env, row["id"], calls)


async def _save_fallback(
    row: dict[str, Any], env: str, code: str, calls: list[CallLog], summaries: list[str], t0: float,
    reasons: list[str] | None = None, puts: list[tuple[bytes, str, str, str, dict[str, Any]]] | None = None,
) -> None:
    reasons = reasons or ["ai_unavailable"] + (["foreign_language"] if row["lang"] != "ko" else [])
    elapsed = int((time.perf_counter() - t0) * 1000)
    async with db.tx() as conn:
        cur = await conn.execute(
            "update app.reports set ai_source = 'rule', ai_latency_ms = %s, needs_review = true, "
            "review_reasons = (select coalesce(array_agg(distinct x), '{}') from unnest(review_reasons || %s::text[]) x), "
            "summary_ko = case when text_masked = %s then %s else summary_ko end, version = version + 1, updated_at = now() where id = %s" + LIVE_GUARD,
            (elapsed, reasons, row["text_masked"], summaries[0], row["id"]),
        )
        if cur.rowcount != 1:  # 직원이 이미 손댔거나 숨긴 신고: 규칙 대체 저장도 덮지 않는다
            await _discard(conn, row, env, calls, puts or [], "fallback", None)
            return
        await conn.execute(
            "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'ai_failed', 'system', %s)",
            (row["id"], Jsonb({"code": code, "latency_ms": elapsed, "reasons": reasons})),
        )
        await conn.execute("select app.notify(%s, 'review_needed', 'duty')", (row["id"],))
        for k, purpose, model, pv, result in puts or []:
            await cache.put(conn, k, purpose, model, pv, result)
        await _insert_calls(conn, env, row["id"], calls)


# ---------------------------------------------------------------- classify_pending
async def classify_pending(limit: int = 20) -> dict[str, Any]:
    t0 = time.perf_counter()
    async with db.tx() as conn:
        cur = await conn.execute(PENDING_SQL, (limit,))
        ids = [r["id"] for r in await cur.fetchall()]
    sem = asyncio.Semaphore(4)

    async def one(rid: Any) -> dict[str, Any]:
        async with sem:
            try:
                return await refine_report(rid, trigger="pending")
            except Exception:
                log.exception("classify_pending item failed")
                return {"status": "fallback"}

    results = await asyncio.gather(*(one(i) for i in ids))
    ok = sum(1 for r in results if r.get("status") == "ok")
    fb = sum(1 for r in results if r.get("status") in ("fallback", "skipped"))
    out = {"picked": len(ids), "ai_ok": ok, "fallback_rule": fb, "took_ms": int((time.perf_counter() - t0) * 1000)}
    try:
        await _recheck_suspicious([i for i, r in zip(ids, results, strict=True) if r.get("status") == "ok"])
    except Exception:
        log.exception("recheck failed")
    return out


async def _recheck_suspicious(ids: list[Any]) -> None:
    """manipulation·spam ≥ 0.5 인 건을 luna로 다시 본다. 결과는 report_events 참고 문구(판정 코드·숫자)로만 남기고 분류는 바꾸지 않는다. live에서만."""
    if not ids or await ai_mode.get_mode() != "live":
        return
    env = ai_mode.get_env()
    async with db.tx() as conn:
        cur = await conn.execute(
            "select id, text_masked from app.reports where id = any(%s) and (coalesce((ai_flags->>'manipulation')::numeric, 0) >= 0.5 "
            "or coalesce((ai_flags->>'spam')::numeric, 0) >= 0.5)",
            (ids,),
        )
        rows = await cur.fetchall()
    for r in rows:
        calls: list[CallLog] = []
        if not await budget.ok(env, openai.EST_COST_RECHECK) or breaker.is_open("luna"):
            return
        t0 = time.perf_counter()
        try:
            out = await openai.recheck(r["text_masked"], 3.0)
        except AiCallError as e:
            fc = _paid_failure("recheck", openai.writer_model(), e, t0)
            calls.append(fc)
            _ledger(fc)
            if e.code in BREAKER_CODES:
                breaker.record_failure("luna")
            async with db.tx() as conn:
                await _insert_calls(conn, env, r["id"], calls)
            continue
        breaker.record_success("luna")
        c = CallLog("recheck", "openai", out.model, tokens_in=out.tokens_in, tokens_out=out.tokens_out, cost_usd=out.cost_usd, latency_ms=out.latency_ms)
        _ledger(c)
        async with db.tx() as conn:
            await conn.execute(
                "insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'ai_classified', 'system', %s)",
                (r["id"], Jsonb({"recheck": out.data["verdict"], "recheck_p": round(float(out.data["confidence"]), 2), "classification_unchanged": True})),
            )
            await _insert_calls(conn, env, r["id"], [c])


# ---------------------------------------------------------------- draft_reply
async def draft_reply(report_id: Any, actor_id: Any, kind: str = "final") -> dict[str, Any]:
    out = await _draft_reply(report_id, actor_id, kind)
    if out.get("hidden"):
        raise ApiError(409, "CONFLICT_STATE", "숨긴 신고에는 초안을 만들 수 없어요.")
    if out.get("changed"):
        raise ApiError(409, "CONFLICT_STATE", "글이 가려져서 초안을 저장하지 않았어요. 다시 만들어 주세요.")
    return out


async def _draft_reply(report_id: Any, actor_id: Any, kind: str) -> dict[str, Any]:
    if kind not in ("final", "progress"):
        raise ValueError("kind")
    t0 = time.perf_counter()
    async with db.tx() as conn:
        cur = await conn.execute(
            "select id, text_masked, category::text as category, resolve_code::text as resolve_code, lang from app.reports where id = %s", (report_id,)
        )
        row = await cur.fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND")
    mode = await ai_mode.get_mode()
    env = ai_mode.get_env()
    cfg = await appsettings.get("ai", {}) or {}
    lang, cat, action = row["lang"], row["category"], row["resolve_code"]
    calls: list[CallLog] = []
    text: str | None = None
    text_ko: str | None = None
    source = "template"
    if mode == "live":
        model = openai.writer_model()
        try:
            if not await budget.ok(env, openai.EST_COST_DRAFT):
                calls.append(CallLog("draft", "openai", model, ok=False, error_code="budget"))
                raise AiCallError("budget")
            if breaker.is_open("luna"):
                calls.append(CallLog("draft", "openai", model, ok=False, error_code="breaker"))
                raise AiCallError("breaker")
            try:
                res = await openai.draft_reply(row["text_masked"], cat, action, lang, kind, float(cfg.get("luna_timeout_s", 2.5)))
            except AiCallError as e:
                fc = _paid_failure("draft", model, e, t0)
                calls.append(fc)
                _ledger(fc)
                if e.code in BREAKER_CODES:
                    breaker.record_failure("luna")
                raise
            breaker.record_success("luna")
            cand = res.data["text"].strip()
            cand_ko = res.data["text_ko"].strip() or None
            bad = bool(validate_reply(cand, lang)) or contains_marker(cand)
            if lang == "ko":
                cand_ko = None
            elif cand_ko is None or validate_reply(cand_ko) or contains_marker(cand_ko):
                bad = True
            c = CallLog("draft", "openai", res.model, tokens_in=res.tokens_in, tokens_out=res.tokens_out, cost_usd=res.cost_usd,
                        latency_ms=res.latency_ms, ok=not bad, error_code="validator" if bad else None)
            calls.append(c)
            _ledger(CallLog("draft", "openai", res.model, res.tokens_in, res.tokens_out, res.cost_usd))
            if not bad:
                text, text_ko, source = cand, cand_ko, "luna"
        except AiCallError:
            pass
    if source != "luna":
        text, text_ko = default_reply(cat, kind, lang, action)
    latency = int((time.perf_counter() - t0) * 1000)
    async with db.tx() as conn:
        # 승인(approve_reply)과 같은 순서로 신고 행을 먼저 잠근다. 안 그러면 초안(replies 행 잠금 → 신고 KEY SHARE)과
        # 승인(신고 FOR UPDATE → replies 행)이 서로 기다려 교착(부하 시험에서 DeadlockDetected 500 재현).
        cur = await conn.execute("select status::text as status, text_masked from app.reports where id = %s for update", (report_id,))
        cur_row = await cur.fetchone()
        if cur_row is None or cur_row["status"] == "hidden":  # 초안을 만드는 동안 숨겨졌다: 글을 남기지 않는다(이미 쓴 호출 비용만 기록)
            await _insert_calls(conn, env, report_id, calls)
            return {"hidden": True}  # 트랜잭션을 커밋해 비용만 남기고, 바깥 draft_reply 가 409 로 바꾼다
        if source == "luna" and cur_row["text_masked"] != row["text_masked"]:  # 쓰는 동안 수동 가림이 들어왔다: 옛 글을 바탕으로 한 초안은 버린다(A-05)
            await _insert_calls(conn, env, report_id, calls)
            return {"changed": True}
        cur = await conn.execute(
            "select id from app.replies where report_id = %s and approved_text is null order by draft_created_at desc nulls last limit 1", (report_id,)
        )
        ex = await cur.fetchone()
        if ex:
            cur = await conn.execute(
                "update app.replies set lang = %s, draft_text = %s, draft_text_ko = %s, draft_source = %s, draft_created_at = now(), draft_created_by = %s "
                "where id = %s returning draft_created_at",
                (lang, text, text_ko, source, actor_id, ex["id"]),
            )
        else:
            cur = await conn.execute(
                "insert into app.replies (report_id, lang, draft_text, draft_text_ko, draft_source, draft_created_at, draft_created_by) "
                "values (%s, %s, %s, %s, %s, now(), %s) returning draft_created_at",
                (report_id, lang, text, text_ko, source, actor_id),
            )
        saved = await cur.fetchone()
        await conn.execute(
            "insert into app.report_events (report_id, type, actor_role, actor_id, detail) "
            "values (%s, 'draft_created', coalesce((select role::text from app.profiles where user_id = %s), 'duty'), %s, %s)",
            (report_id, actor_id, actor_id, Jsonb({"source": source, "kind": kind, "lang": lang, "latency_ms": latency})),
        )
        await _insert_calls(conn, env, report_id, calls)
    created: datetime = saved["draft_created_at"]
    return {"text": text, "lang": lang, "text_ko": text_ko, "source": source, "created_at": created.isoformat(), "latency_ms": latency}
