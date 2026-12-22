"""12/20 정밀 분석(ai 갈래) 시험: A-02(a) 일시 실패 재시도 · A-03 늦은 AI 부분 저장 · A-05 가림 중 요약·초안 · A-06 숫자 반복 · A-19 Jev 검증 실패 비용.

AI는 mock·가짜 함수만 쓴다(live 호출 없음). DB 시험은 is_test 신고만 만들고 끝에 보관 처리한다.
"""
from __future__ import annotations

import httpx
import pytest

from app.adapters import jev, openai
from app.core import db
from app.core.errors import ApiError
from app.domain.ai import budget, classify, pipeline
from app.domain.ai.intake import mask_pii_regex, normalize
from tests.ai.conftest import get_calls, get_events, get_report, rand_word
from tests.ai.test_adapters import _install, _jev_body


# ---------------------------------------------------------------- A-06
@pytest.mark.parametrize("src", ["10000원", "100000원", "1111호", "2000000", "번호 0000"])
def test_normalize_keeps_digit_runs(src):
    assert normalize(src) == src


def test_normalize_still_collapses_non_digit_repeats():
    assert normalize("ㅋㅋㅋㅋㅋ") == "ㅋㅋㅋ"
    assert normalize("아" * 10 + "!!!!!!!!!") == "아아아!!!"


def test_zero_ending_phone_still_masked_after_normalize():
    masked, kinds = mask_pii_regex(normalize("전화 010-1234-0000 입니다"))
    assert "phone" in kinds and "0000" not in masked
    masked2, kinds2 = mask_pii_regex(normalize("01000000000"))
    assert "phone" in kinds2


# ---------------------------------------------------------------- A-19
@pytest.mark.asyncio
async def test_jev_schema_failure_carries_usage(monkeypatch):
    monkeypatch.setenv("JEV_API_KEY", "k")
    bad = _jev_body()
    bad["answers"]["pii"] = {"noul": 1.5}  # 응답은 왔지만 검증에 걸린다
    _install(monkeypatch, jev, lambda req: httpx.Response(200, json=bad))
    with pytest.raises(jev.AiCallError) as e:
        await jev.classify("글", 1.5)
    assert e.value.code == "schema"
    assert getattr(e.value, "tokens_in", 0) == 1670


@pytest.mark.asyncio
async def test_jev_schema_failure_without_usage_is_zero(monkeypatch):
    monkeypatch.setenv("JEV_API_KEY", "k")
    _install(monkeypatch, jev, lambda req: httpx.Response(200, json={"answers": {}}))
    with pytest.raises(jev.AiCallError) as e:
        await jev.classify("글", 1.5)
    assert e.value.code == "schema" and getattr(e.value, "tokens_in", 0) == 0


@pytest.mark.asyncio
async def test_jev_schema_failure_records_cost(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "live")

    async def ok(env, est):
        return True

    async def bad(mode, text, timeout):
        raise jev.PaidCallError("schema", 1670, 120)

    monkeypatch.setattr(budget, "ok", ok)
    monkeypatch.setattr(classify, "classify", bad)
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요")
    await pipeline.refine_report(rid)
    calls = [c for c in await get_calls(rid) if c["purpose"] == "classify"]
    assert len(calls) == 1 and calls[0]["error_code"] == "schema" and not calls[0]["ok"]
    assert calls[0]["tokens_in"] == 1670 and float(calls[0]["cost_usd"]) > 0


# ---------------------------------------------------------------- A-03
async def _acts_during_ai(monkeypatch, sql: str, *events: str) -> None:
    real = pipeline._jev_step

    async def step(row, *a, **k):
        out = await real(row, *a, **k)
        async with db.tx() as conn:
            await conn.execute(sql, (row["id"],))
            for t in events:
                await conn.execute("insert into app.report_events (report_id, type, actor_role, detail) values (%s, %s, 'duty', '{}'::jsonb)", (row["id"], t))
        return out

    monkeypatch.setattr(pipeline, "_jev_step", step)


@pytest.mark.asyncio
async def test_late_ai_keeps_pii_verdict_when_acked(make_report, monkeypatch):
    await _acts_during_ai(monkeypatch, "update app.reports set status = 'acked' where id = %s")
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", category="noise")
    out = await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert out["status"] != "ok" or row["status"] == "acked"
    assert row["ai_flags"] and "pii" in row["ai_flags"], "열람 뒤에 도착해도 개인정보 판정은 저장돼야 한다"
    assert row["summary_ko"] and row["ai_classified_at"] is not None and row["ai_model"] == "mock"


@pytest.mark.asyncio
async def test_late_ai_staff_fields_still_protected(make_report, monkeypatch):
    await _acts_during_ai(
        monkeypatch,
        "update app.reports set category = 'safety', urgency = 'urgent', ai_source = 'human', needs_review = false, summary_ko = '직원이 고친 요약' where id = %s",
        "reassigned",
    )
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", category="noise")
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["category_t"] == "safety" and row["urgency_t"] == "urgent" and row["ai_source"] == "human"
    assert row["summary_ko"] == "직원이 고친 요약" and row["needs_review"] is False
    assert row["ai_flags"] and "pii" in row["ai_flags"]
    assert not any(e["type"] == "grouped" for e in await get_events(rid))


@pytest.mark.asyncio
async def test_pending_skips_hidden(make_report):
    rid = await make_report(f"{rand_word()} 숨긴 민원", minutes_ago=5)
    async with db.tx() as conn:
        await conn.execute("update app.reports set status = 'hidden' where id = %s", (rid,))
        cur = await conn.execute(pipeline.PENDING_SQL, (100000,))
        assert rid not in {r["id"] for r in await cur.fetchall()}


# ---------------------------------------------------------------- A-05
@pytest.mark.asyncio
async def test_mask_during_refine_does_not_restore_summary(make_report, monkeypatch):
    await _acts_during_ai(monkeypatch, "update app.reports set text_masked = '○○○○ 가림', summary_ko = '가림 뒤 요약' where id = %s")
    rid = await make_report(f"{rand_word()} 김철수 사장님 사연이에요")
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["summary_ko"] == "가림 뒤 요약" and row["text_masked"] == "○○○○ 가림"
    assert row["ai_flags"] and row["ai_classified_at"] is not None  # 나머지 결과는 저장된다


@pytest.mark.asyncio
async def test_mask_during_draft_discards_draft(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "live")
    rid = await make_report(f"{rand_word()} 김철수 사장님 사연이에요")

    async def ok(env, est):
        return True

    async def fake(masked, cat, action, lang, kind, timeout):
        async with db.tx() as conn:  # AI 가 쓰는 동안 당번이 가렸다
            await conn.execute("update app.reports set text_masked = '○○○○ 가림' where id = %s", (rid,))
        return openai.WriterResult({"text": "신고해 주셔서 감사합니다. 확인 후 조치하겠습니다.", "text_ko": ""}, 100, 50, 10, "m")

    monkeypatch.setattr(budget, "ok", ok)
    monkeypatch.setattr(openai, "draft_reply", fake)
    with pytest.raises(ApiError) as ei:
        await pipeline.draft_reply(rid, None, "final")
    assert ei.value.status == 409
    async with db.tx() as conn:
        cur = await conn.execute("select count(*) as n from app.replies where report_id = %s and draft_text is not null", (rid,))
        assert (await cur.fetchone())["n"] == 0
    assert len([c for c in await get_calls(rid) if c["purpose"] == "draft"]) == 1  # 이미 쓴 호출 비용은 남는다


# ---------------------------------------------------------------- A-02 (a)
async def _age(rid, minutes: int = 10) -> None:
    async with db.tx() as conn:
        await conn.execute("update app.reports set ai_attempted_at = now() - make_interval(mins => %s) where id = %s", (minutes, rid))


async def _pending(rid) -> bool:
    async with db.tx() as conn:
        cur = await conn.execute(pipeline.PENDING_SQL, (100000,))
        return rid in {r["id"] for r in await cur.fetchall()}


@pytest.mark.asyncio
async def test_transient_fallback_is_retried(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "fail")  # 시간 초과로 대체 저장
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["summary_ko"] and "pii" not in (row["ai_flags"] or {})
    assert not await _pending(rid)  # 2분이 안 지났다
    await _age(rid)
    assert await _pending(rid)
    monkeypatch.setenv("AI_MODE", "mock")  # 복구
    out = await pipeline.refine_report(rid, trigger="pending")
    assert out["status"] == "ok"
    row = await get_report(rid)
    assert row["ai_flags"] and "pii" in row["ai_flags"] and row["ai_classified_at"] is not None
    assert not await _pending(rid)


@pytest.mark.asyncio
async def test_transient_retry_is_capped_at_two(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "fail")
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    await pipeline.refine_report(rid)
    for _ in range(2):
        await _age(rid)
        assert await _pending(rid)
        await pipeline.refine_report(rid, trigger="pending")
    await _age(rid)
    assert not await _pending(rid), "건당 재시도는 2번까지"


@pytest.mark.asyncio
async def test_non_transient_fallback_is_not_retried(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "off")
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    await pipeline.refine_report(rid)
    await _age(rid)
    assert not await _pending(rid)


# ---------------------------------------------------------------- R1R-01 · R1R-02 · R1R-07 (12/21 재검토)
@pytest.mark.asyncio
async def test_late_ai_abuse_verdict_hides_from_merchant(make_report, monkeypatch):
    """R1R-01: 열람이 AI보다 먼저 끝나도 욕설 판정이면 is_flagged 가 서서 가게·둘러보기에 안 나간다."""
    from app.domain.reports import view

    await _acts_during_ai(monkeypatch, "update app.reports set status = 'acked' where id = %s")
    rid = await make_report(f"{rand_word()} 씨발 가게 앞 음악 소리가 커요", category="noise")
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["status"] == "acked" and row["ai_flags"]["abuse"] >= 0.5 and row["ai_flags"]["pii"] < 0.5
    assert row["is_flagged"] is True and row["flag_reason"] == "abuse"
    assert view.pii_cleared(row, 0.5) is True  # 개인정보 판정만으로는 통과였다 — is_flagged 가 막는 것이 이 시험의 요점


@pytest.mark.asyncio
async def test_late_ai_keeps_staff_flag_reason(make_report, monkeypatch):
    """R1R-01: 직원이 이미 쓴 표시·사유는 덮지 않는다."""
    await _acts_during_ai(monkeypatch, "update app.reports set status = 'acked', is_flagged = true, flag_reason = 'staff_note' where id = %s")
    rid = await make_report(f"{rand_word()} 씨발 가게 앞 음악 소리가 커요")
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["is_flagged"] is True and row["flag_reason"] == "staff_note"


@pytest.mark.asyncio
async def test_late_ai_clean_text_stays_unflagged(make_report, monkeypatch):
    await _acts_during_ai(monkeypatch, "update app.reports set status = 'acked' where id = %s")
    rid2 = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요")
    await pipeline.refine_report(rid2)
    row2 = await get_report(rid2)
    assert row2["is_flagged"] is False and row2["flag_reason"] is None


async def _fail_then(monkeypatch, make_report, second: str, text: str = "가게 앞 음악 소리가 커요"):
    monkeypatch.setenv("AI_MODE", "fail")
    rid = await make_report(f"{rand_word()} {text}", minutes_ago=5)
    await pipeline.refine_report(rid)  # 일시 실패 1회(timeout)
    return rid


async def _schema_mode(monkeypatch):
    monkeypatch.setenv("AI_MODE", "live")

    async def ok(env, est):
        return True

    async def bad(mode, text, timeout):
        raise jev.PaidCallError("schema", 1670, 120)

    monkeypatch.setattr(budget, "ok", ok)
    monkeypatch.setattr(classify, "classify", bad)


@pytest.mark.asyncio
async def test_transient_then_schema_is_capped(make_report, monkeypatch):
    """R1R-02: 일시 실패 뒤 재시도가 schema(비일시)로 끝나도 재집기는 멈춘다(유료 호출 반복 방지)."""
    rid = await _fail_then(monkeypatch, make_report, "schema")
    await _schema_mode(monkeypatch)
    picks = 0
    for _ in range(6):
        await _age(rid)
        if not await _pending(rid):
            break
        picks += 1
        await pipeline.refine_report(rid, trigger="pending")
    assert picks <= 2, f"재시도는 2번까지여야 한다(실제 {picks})"
    await _age(rid)
    assert not await _pending(rid)


@pytest.mark.asyncio
async def test_transient_then_off_is_capped(make_report, monkeypatch):
    rid = await _fail_then(monkeypatch, make_report, "off")
    monkeypatch.setenv("AI_MODE", "off")
    picks = 0
    for _ in range(6):
        await _age(rid)
        if not await _pending(rid):
            break
        picks += 1
        await pipeline.refine_report(rid, trigger="pending")
    assert picks <= 2, f"재시도는 2번까지여야 한다(실제 {picks})"


@pytest.mark.asyncio
async def test_retry_success_clears_ai_unavailable(make_report, monkeypatch):
    """R1R-07: 재시도가 성공하면 '확인 필요'와 ai_unavailable 사유가 사라진다."""
    rid = await _fail_then(monkeypatch, make_report, "ok")
    row = await get_report(rid)
    assert row["needs_review"] is True and "ai_unavailable" in row["review_reasons"]
    await _age(rid)
    monkeypatch.setenv("AI_MODE", "mock")
    out = await pipeline.refine_report(rid, trigger="pending")
    assert out["status"] == "ok"
    row = await get_report(rid)
    assert "ai_unavailable" not in row["review_reasons"] and row["needs_review"] is False


@pytest.mark.asyncio
async def test_retry_success_keeps_new_ai_reasons(make_report, monkeypatch):
    """R1R-07: 이번 판정이 따로 확인을 요구하면(스팸 판정 등) 그 사유는 남고 ai_unavailable 만 빠진다."""
    rid = await _fail_then(monkeypatch, make_report, "ok", text="!!! ???")
    await _age(rid)
    monkeypatch.setenv("AI_MODE", "mock")
    await pipeline.refine_report(rid, trigger="pending")
    row = await get_report(rid)
    assert "ai_unavailable" not in row["review_reasons"]
    assert row["needs_review"] is bool(row["review_reasons"])
