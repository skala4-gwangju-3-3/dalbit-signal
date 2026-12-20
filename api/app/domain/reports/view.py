"""신고 읽기 모델: 목록·상세 응답을 계약(ReportCore, ReportDetail) 모양으로 만든다."""
from __future__ import annotations

import hmac
from datetime import UTC, datetime
from typing import Any

from app.core.auth import Principal
from app.core.http import iso, status_token
from app.domain.reports.redact import HIDDEN_SUMMARY, pii_flagged, summary_for

OPEN = ("received", "assigned", "acked")

CORE_SELECT = """
select r.id, r.public_code, r.zone_id, z.name as zone_name, r.area_id,
       v.effective_status::text as status, r.status::text as raw_status, r.category::text as category, r.urgency::text as urgency,
       r.summary_ko, r.ai_flags, r.ai_source::text as ai_source, r.ai_confidence, r.needs_review, r.review_reasons, r.is_flagged,
       r.emergency_notice, r.created_at, r.updated_at, r.ack_due_at, r.action_due_at, r.reply_due_at,
       r.acked_at, r.resolved_at, r.replied_at, v.ack_remaining_s, v.action_remaining_s, v.reply_remaining_s,
       cardinality(r.store_ids) as store_count, r.group_id,
       (select count(*) from app.reports g where (g.id = coalesce(r.group_id, r.id) or g.group_id = coalesce(r.group_id, r.id))
           and g.archived_at is null and g.status <> 'hidden')::int as group_size,
       r.is_demo_case, r.demo_shift_min, r.is_synthetic, r.lang
  from app.reports r
  join app.zones z on z.id = r.zone_id
  join app.v_report_state v on v.id = r.id
"""


def deadline(created_at: datetime, due_at: datetime, done_at: datetime | None, remaining_s: int) -> dict[str, Any]:
    """state: done / overdue / warn(남은 시간 < 기한 길이의 20%) / ok."""
    if done_at is not None:
        state = "done"
    elif remaining_s < 0:
        state = "overdue"
    else:
        length = max((due_at - created_at).total_seconds(), 1.0)
        state = "warn" if remaining_s < 0.2 * length else "ok"
    return {"due_at": iso(due_at), "done_at": iso(done_at), "remaining_s": int(remaining_s), "state": state}


def core(r: dict[str, Any], p: Principal, pii_min: float = 0.5) -> dict[str, Any]:
    demo_path = None
    if r["is_demo_case"] and p.role == "ops" and not p.read_only:  # 둘러보기에는 신고자 상태 링크(쓰기 가능한 토큰)를 주지 않는다
        demo_path = f"/s/{r['public_code']}?t={status_token(r['public_code'])}"
    return {
        "id": str(r["id"]),
        "public_code": r["public_code"],
        "zone_id": r["zone_id"],
        "zone_name": r["zone_name"],
        "area_id": r["area_id"],
        "status": r["status"],
        "category": r["category"],
        "urgency": r["urgency"],
        # 둘러보기는 로그인 없이 열린다 → 개인정보 의심 건은 요약도 숨긴다(직원 로그인에는 그대로)
        "summary_ko": HIDDEN_SUMMARY if p.read_only and r["summary_ko"] is not None and pii_flagged(r, pii_min) else summary_for(p.role, r["summary_ko"], r, pii_min),
        "ai_source": r["ai_source"],
        "ai_confidence": float(r["ai_confidence"]) if r["ai_confidence"] is not None else None,
        "needs_review": r["needs_review"],
        "review_reasons": list(r["review_reasons"] or []),
        "is_flagged": r["is_flagged"],
        "emergency_notice": r["emergency_notice"],
        "created_at": iso(r["created_at"]),
        "updated_at": iso(r["updated_at"]),
        "deadlines": {
            "ack": deadline(r["created_at"], r["ack_due_at"], r["acked_at"], r["ack_remaining_s"]),
            "action": deadline(r["created_at"], r["action_due_at"], r["resolved_at"], r["action_remaining_s"]),
            "reply": deadline(r["created_at"], r["reply_due_at"], r["replied_at"], r["reply_remaining_s"]),
        },
        "store_count": r["store_count"],
        "group_id": str(r["group_id"]) if r["group_id"] else None,
        "group_size": max(int(r["group_size"]), 1),
        "is_demo_case": r["is_demo_case"],
        "demo_shift_min": r["demo_shift_min"],
        "demo_status_path": demo_path,
        "is_synthetic": r["is_synthetic"],
        "lang": r["lang"],
    }


def scope_sql(p: Principal) -> tuple[str, list[Any]]:
    """역할 범위: 가게는 자기 가게가 배정된 건만. 나머지는 전체."""
    if p.role == "merchant":
        return " and r.store_ids @> array[%s]::uuid[]", [p.store_id]
    return "", []


# 시험 신고(is_test)는 서버 표식으로만 가른다. 글 머리말([QA시험])은 시민이 공개 접수로 흉내 낼 수 있어 쓰지 않는다(QB-03/AI-3).
# is_test 는 내부 비밀을 가진 시험 접수와 시험 정리만 켠다. 목록·개수·지표의 기본 조건에 이미 들어 있어, 둘러보기에서도 같은 조건을 한 번 더 건다.
QA_HIDE_SQL = " and not r.is_test"


def qa_hide_sql(p: Principal) -> str:
    return QA_HIDE_SQL if p.read_only else ""


def tab_sql(tab: str) -> str:
    return {
        "review": " and r.needs_review and v.effective_status in ('received','assigned','acked','resolved')",
        "open": " and v.effective_status in ('received','assigned','acked')",
        "awaiting_reply": " and v.effective_status = 'resolved'",
        "done": " and v.effective_status in ('replied','escalated')",
        "all": "",
    }[tab]


def _flag(flags: dict[str, Any] | None, k: str) -> float | None:
    v = (flags or {}).get(k)
    return float(v) if v is not None else None


def detail(
    r: dict[str, Any],
    p: Principal,
    *,
    pii_min: float = 0.5,
    text_masked: str | None,
    ai_row: dict[str, Any],
    stores: list[dict[str, Any]],
    events: list[dict[str, Any]],
    draft: dict[str, Any] | None,
    approved: list[dict[str, Any]],
    resolve_code: str | None,
    resolve_memo: str | None,
    feedback_score: int | None,
    undo_until: datetime | None,
) -> dict[str, Any]:
    out = core(r, p, pii_min)
    flags = ai_row.get("ai_flags") or {}
    lang_ko = r["lang"] == "ko"
    summary = r["summary_ko"]
    if summary is None:
        src = None
    elif lang_ko:
        src = "template"
    else:
        src = None if summary.startswith(("외국어 민원(번역 없음)", "외국어 신고(번역 없음)")) else "luna"
    out.update(
        {
            "text_masked": text_masked,
            "ai": {
                "model": ai_row.get("ai_model"),
                "category_p": float(ai_row["ai_cat_p"]) if ai_row.get("ai_cat_p") is not None else None,
                "urgency_p": float(ai_row["ai_urg_p"]) if ai_row.get("ai_urg_p") is not None else None,
                "flags": {k: _flag(flags, k) for k in ("manipulation", "abuse", "pii", "spam") if k in flags},
                "attempted_at": iso(ai_row.get("ai_attempted_at")),
                "classified_at": iso(ai_row.get("ai_classified_at")),
                "latency_ms": ai_row.get("ai_latency_ms"),
                "summary_source": src,
            },
            "stores": stores,
            "events": events,
            "replies": {"draft": draft, "approved": approved},
            "resolve_code": resolve_code,
            "resolve_memo": resolve_memo,
            "feedback_score": feedback_score,
            "undo_until": iso(undo_until),
        }
    )
    return out


def event_row(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(e["id"]),
        "at": iso(e["created_at"]),
        "type": e["type"],
        "actor_role": e["actor_role"],
        "actor_name": e.get("actor_name"),
        "detail": e["detail"] or {},
    }


def can_see_text(p: Principal, ai_row: dict[str, Any], pii_min: float) -> bool:
    """가게와 둘러보기(로그인 없이 누구나 여는 보기 전용)에는 개인정보 의심 글을 숨긴다(당번이 손으로 가린 뒤에 열린다)."""
    if p.role != "merchant" and not p.read_only:
        return True
    pii = (ai_row.get("ai_flags") or {}).get("pii")
    return not (pii is not None and float(pii) >= pii_min)


def now_utc() -> datetime:
    return datetime.now(UTC)


_ = hmac
