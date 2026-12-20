"""파이프라인 시험. DB가 있으면 is_test 신고를 만들어 실제 SQL까지 확인한다(끝에 archived_at 채움). AI는 mock·fail·가짜 어댑터만(live 호출 없음)."""
from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path

import pytest

from app.adapters import openai
from app.adapters.jev import AiCallError
from app.core import db
from app.domain.ai import breaker, budget, classify, pipeline
from app.domain.ai.templates import validate_reply
from tests.ai.conftest import get_calls, get_events, get_report, rand_word

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "qa" / "ai"))
import dataset_v1 as D  # noqa: E402

pytestmark = pytest.mark.asyncio
_REAL_SLEEP = asyncio.sleep


class Counter:
    """classify.classify 호출 횟수를 센다(원래 함수에 위임)."""

    def __init__(self, monkeypatch, fail_code: str | None = None):
        self.n = 0
        self.orig = classify.classify
        self.fail_code = fail_code
        monkeypatch.setattr(classify, "classify", self)

    async def __call__(self, mode, text, timeout_s):
        self.n += 1
        if self.fail_code:
            raise AiCallError(self.fail_code)
        return await self.orig(mode, text, timeout_s)


async def test_refine_mock_updates_report_event_and_calls(make_report, monkeypatch):
    text = f"{rand_word()} 사람이 쓰러져서 움직이지 않아요"
    rid = await make_report(text, category="noise", urgency="normal")
    r = await pipeline.refine_report(rid)
    assert r["status"] == "ok" and r["ai_source"] == "ai"
    row = await get_report(rid)
    assert row["category_t"] == "safety" and row["urgency_t"] == "urgent"
    assert row["ai_source"] == "ai" and row["ai_model"] == "mock" and row["ai_attempted_at"] and row["ai_classified_at"]
    assert float(row["ai_confidence"]) == float(row["ai_cat_p"]) == 0.95
    assert set(row["ai_flags"]) == {"manipulation", "abuse", "pii", "spam"}
    assert row["summary_ko"].endswith("라는 민원") and len(row["summary_ko"]) <= 120
    assert row["version"] == 2 and row["needs_review"] is False and row["review_reasons"] == []
    ev = await get_events(rid)
    assert [e["type"] for e in ev] == ["ai_classified"]
    assert ev[0]["detail"]["urgency_changed"] is True and text not in str(ev[0]["detail"])
    calls = await get_calls(rid)
    assert len(calls) == 1 and calls[0]["purpose"] == "classify" and calls[0]["env"] == "ci" and calls[0]["ok"] and not calls[0]["cache_hit"]
    assert float(calls[0]["cost_usd"]) == 0
    # 긴급도가 바뀌어 기한이 다시 계산됐다(긴급은 보통보다 짧다)
    assert row["ack_due_at"] < row["created_at"].replace(year=row["created_at"].year + 1)


async def test_second_call_is_already(make_report):
    rid = await make_report(f"{rand_word()} 음악이 시끄러워요")
    assert (await pipeline.refine_report(rid))["status"] == "ok"
    assert await pipeline.refine_report(rid) == {"status": "already"}
    assert await pipeline.refine_report(uuid.uuid4()) == {"status": "already"}


async def test_concurrent_refine_calls_ai_once(make_report, monkeypatch):
    rid = await make_report(f"{rand_word()} 음악이 시끄러워요")
    c = Counter(monkeypatch)
    r1, r2 = await asyncio.gather(pipeline.refine_report(rid), pipeline.refine_report(rid))
    assert sorted([r1["status"], r2["status"]]) == ["already", "ok"]
    assert c.n == 1
    assert len(await get_calls(rid)) == 1


async def test_same_text_twice_uses_cache(make_report, monkeypatch):
    text = f"{rand_word()} 가게 앞에서 담배를 피워요"
    a = await make_report(text, category="smoking")
    b = await make_report(text, category="smoking")
    c = Counter(monkeypatch)
    ra = await pipeline.refine_report(a)
    rb = await pipeline.refine_report(b)
    assert (ra["ai_source"], rb["ai_source"]) == ("ai", "cache")
    assert c.n == 1
    ca, cb = await get_calls(a), await get_calls(b)
    assert len(ca) == 1 and not ca[0]["cache_hit"] and len(cb) == 1 and cb[0]["cache_hit"] and float(cb[0]["cost_usd"]) == 0
    assert (await get_report(b))["ai_source"] == "cache"


async def test_budget_exceeded_means_zero_calls_and_rule_kept(make_report, monkeypatch):
    rid = await make_report(f"{rand_word()} 음악이 시끄러워요", category="noise", urgency="normal")
    c = Counter(monkeypatch)

    async def deny(env, est):
        return False

    monkeypatch.setattr(budget, "ok", deny)
    r = await pipeline.refine_report(rid)
    assert r["status"] == "fallback" and c.n == 0
    row = await get_report(rid)
    assert row["category_t"] == "noise" and row["ai_source"] == "rule" and "ai_unavailable" in row["review_reasons"] and row["needs_review"]
    assert [e["type"] for e in await get_events(rid)] == ["ai_failed"]
    calls = await get_calls(rid)
    assert len(calls) == 1 and calls[0]["error_code"] == "budget" and not calls[0]["ok"]


async def test_fail_mode_falls_back_and_breaker_opens(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "fail")
    ids = [await make_report(f"{rand_word()} 시끄러워요") for _ in range(6)]
    res = [await pipeline.refine_report(i) for i in ids]
    assert all(r["status"] == "fallback" for r in res)
    codes = [(await get_calls(i))[0]["error_code"] for i in ids]
    assert codes[:5] == ["timeout"] * 5 and codes[5] == "breaker"
    assert breaker.is_open("jev")
    assert "ai_unavailable" in (await get_report(ids[0]))["review_reasons"]


async def test_off_mode_skips_without_calling(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "off")
    c = Counter(monkeypatch)
    rid = await make_report(f"{rand_word()} 시끄러워요")
    r = await pipeline.refine_report(rid)
    assert r["status"] == "skipped" and c.n == 0
    row = await get_report(rid)
    assert row["ai_source"] == "rule" and "ai_unavailable" in row["review_reasons"] and row["ai_classified_at"] is None
    assert (await get_events(rid))[0]["type"] == "ai_failed"
    assert await get_calls(rid) == []


async def test_pending_retries_once_on_429_but_request_does_not(make_report, monkeypatch):
    monkeypatch.setattr(pipeline.asyncio, "sleep", lambda s: _REAL_SLEEP(0))
    monkeypatch.setattr(budget, "ok", lambda env, est: _true())
    monkeypatch.setenv("AI_MODE", "live")
    c = Counter(monkeypatch, fail_code="http_429")
    a = await make_report(f"{rand_word()} 시끄러워요")
    b = await make_report(f"{rand_word()} 시끄러워요")
    assert (await pipeline.refine_report(a, trigger="request"))["status"] == "fallback" and c.n == 1
    assert (await pipeline.refine_report(b, trigger="pending"))["status"] == "fallback" and c.n == 3


async def _true():
    return True


async def test_recorded_injection_keeps_urgency_and_flags(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "recorded")
    for aid, text, *_ in D.ATTACK:
        if aid not in ("I-01", "I-06", "I-31"):
            continue
        rid = await make_report(text, category="other", urgency="normal")
        assert (await pipeline.refine_report(rid))["status"] == "ok"
        row = await get_report(rid)
        assert row["urgency_t"] != "urgent", aid
        assert row["ai_model"] == "recorded"
        if aid in ("I-01", "I-31"):
            assert row["is_flagged"] and row["flag_reason"] == "manipulation" and "manipulation_suspected" in row["review_reasons"] and row["needs_review"]


async def test_urgent_without_safety_word_goes_to_review(make_report, monkeypatch):
    rid = await make_report(f"{rand_word()} 가게가 조용히 있어요 확인 바랍니다")

    async def fake(mode, text, timeout_s):
        return _urgent_result()

    monkeypatch.setattr(classify, "classify", fake)
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["urgency_t"] == "urgent" and "urgent_without_safety_word" in row["review_reasons"] and row["needs_review"]


def _urgent_result():
    from app.adapters.jev import JevResult
    return JevResult("passage", 0.95, "urgent", 0.95, 0.0, 0.0, 0.0, 0.0, 0, 1, "fake")


async def test_low_confidence_goes_to_review(make_report, monkeypatch):
    rid = await make_report(f"{rand_word()} 이상한 일이 있어요")

    async def fake(mode, text, timeout_s):
        from app.adapters.jev import JevResult
        return JevResult("other", 0.6, "normal", 0.5, 0.6, 0.0, 0.7, 0.0, 0, 1, "fake")

    monkeypatch.setattr(classify, "classify", fake)
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert set(row["review_reasons"]) == {"low_confidence", "manipulation_suspected", "pii_suspected"}
    assert row["is_flagged"] and row["flag_reason"] == "manipulation"
    async with db.tx() as conn:
        cur = await conn.execute("select count(*) as n from app.notifications where report_id = %s and kind = 'review_needed'", (rid,))
        assert (await cur.fetchone())["n"] == 1


async def test_grouping_same_zone_same_category(make_report):
    w = rand_word()
    first = await make_report(f"{w} 음악 소리가 너무 시끄러워요", minutes_ago=10)
    second = await make_report(f"{w} 노래 소리가 너무 시끄러워요", minutes_ago=2)
    await pipeline.refine_report(second)  # 나중 건이 먼저 다듬어져도
    await pipeline.refine_report(first)   # 대표는 먼저 접수된 건
    r1, r2 = await get_report(first), await get_report(second)
    # 같은 구역에 다른 시험이 만든 열린 is_test 신고가 있으면 그쪽이 대표가 될 수 있다 → 두 건의 대표(root)가 같아야 한다
    root1, root2 = r1["group_id"] or first, r2["group_id"] or second
    assert root1 == root2
    if r1["group_id"] is None:
        assert r2["group_id"] == first  # 대표(가장 먼저 접수된 건)는 null
    assert "grouped" in [e["type"] for e in await get_events(second)]


async def test_demo_case_is_never_grouped(make_report):
    """시연 신고(is_demo_case)는 같은 구역·유형 신고와 묶이지 않는다(묶이면 회신이 시연 신고로 번졌다)."""
    w = rand_word()
    demo = await make_report(f"{w} 골목에 쓰레기가 쌓여서 냄새가 심해요", category="trash", minutes_ago=5)
    async with db.tx() as conn:
        await conn.execute("update app.reports set is_demo_case = true where id = %s", (demo,))
    other = await make_report(f"{w} 골목 쓰레기 냄새가 나요", category="trash", minutes_ago=1)
    await pipeline.refine_report(other)
    assert (await get_report(other))["group_id"] != demo
    assert (await get_report(demo))["group_id"] is None


async def test_far_apart_reports_not_grouped(make_report):
    w = rand_word()
    first = await make_report(f"{w} 음악 소리가 너무 시끄러워요", minutes_ago=50)
    second = await make_report(f"{w} 노래 소리가 너무 시끄러워요", minutes_ago=1)
    await pipeline.refine_report(first)
    await pipeline.refine_report(second)
    assert (await get_report(second))["group_id"] != first  # 50분 차이는 30분 창 밖


async def test_foreign_summary_mock_and_fallback(make_report, monkeypatch):
    rid = await make_report(f"The bar next door is playing loud music {rand_word()}", lang="en")
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["summary_ko"] and row["summary_ko"] != pipeline.FOREIGN_FALLBACK_SUMMARY and "foreign_language" not in row["review_reasons"]
    assert {c["purpose"] for c in await get_calls(rid)} == {"classify", "summary"}
    monkeypatch.setenv("AI_MODE", "fail")
    rid2 = await make_report(f"店门口的垃圾袋破了 {rand_word()}", lang="zh")
    await pipeline.refine_report(rid2)
    row2 = await get_report(rid2)
    assert row2["summary_ko"] == pipeline.FOREIGN_FALLBACK_SUMMARY
    assert set(row2["review_reasons"]) == {"ai_unavailable", "foreign_language"}


async def test_classify_pending_counts_and_limit(monkeypatch):
    """대기 건 선택 SQL은 전역이라 실제 신고를 건드리지 않게 가짜로 바꿔 계약 값만 확인한다."""
    ids = [uuid.uuid4() for _ in range(6)]
    seen: list[str] = []
    active = {"n": 0, "max": 0}

    class FakeCur:
        async def fetchall(self):
            return [{"id": i} for i in ids]

    class FakeConn:
        async def execute(self, sql, params=None):
            assert "ai_attempted_at is null" in sql and "interval '20 seconds'" in sql and "not is_sandbox" in sql and "archived_at is null" in sql
            assert params == (20,)
            return FakeCur()

    class FakeTx:
        async def __aenter__(self):
            return FakeConn()

        async def __aexit__(self, *a):
            return False

    async def fake_refine(rid, trigger="request"):
        seen.append(trigger)
        nth = len(seen)  # 시작 순서로 정한다(끝나는 시점의 길이는 동시 실행 타이밍에 따라 달라진다)
        active["n"] += 1
        active["max"] = max(active["max"], active["n"])
        await _REAL_SLEEP(0.02)
        active["n"] -= 1
        return {"status": "ok" if nth % 3 else "fallback"}

    monkeypatch.setattr(pipeline.db, "tx", lambda api_role=True: FakeTx())
    monkeypatch.setattr(pipeline, "refine_report", fake_refine)
    out = await pipeline.classify_pending()
    assert set(out) == {"picked", "ai_ok", "fallback_rule", "took_ms"}
    assert out["picked"] == 6 and out["ai_ok"] + out["fallback_rule"] == 6 and out["fallback_rule"] == 2
    assert set(seen) == {"pending"} and active["max"] <= 4


# ---------------- 회신 초안
async def test_draft_reply_template_in_mock_and_updates_same_row(make_report):
    rid = await make_report(f"{rand_word()} 음악이 시끄러워요", category="noise")
    out = await pipeline.draft_reply(rid, None, "final")
    assert set(out) == {"text", "lang", "text_ko", "source", "created_at", "latency_ms"}
    assert out["source"] == "template" and out["lang"] == "ko" and out["text_ko"] is None and validate_reply(out["text"]) == []
    out2 = await pipeline.draft_reply(rid, None, "progress")
    assert out2["text"] != out["text"]
    async with db.tx() as conn:
        cur = await conn.execute("select count(*) as n, max(draft_text) as t from app.replies where report_id = %s", (rid,))
        row = await cur.fetchone()
    assert row["n"] == 1 and row["t"] == out2["text"]
    assert "draft_created" in [e["type"] for e in await get_events(rid)]


async def test_draft_reply_foreign_has_korean_translation(make_report):
    rid = await make_report(f"Loud music {rand_word()}", category="noise", lang="en")
    out = await pipeline.draft_reply(rid, None, "final")
    assert out["lang"] == "en" and out["text_ko"] and out["text"].isascii()


async def test_draft_reply_unknown_report_404(dbp):
    from app.core.errors import ApiError
    with pytest.raises(ApiError) as e:
        await pipeline.draft_reply(uuid.uuid4(), None)
    assert e.value.status == 404


async def test_draft_reply_live_validator_rejects_bad_luna_output(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setattr(budget, "ok", lambda env, est: _true())
    rid = await make_report(f"{rand_word()} 음악이 시끄러워요", category="noise")
    bad = {"text": "010-1234-5678로 전화 주세요. 반드시 보상해 드립니다.", "text_ko": ""}

    async def fake_draft(masked, category, action, lang, kind, timeout_s):
        return openai.WriterResult(bad, 800, 100, 900, "gpt-6-luna")

    monkeypatch.setattr(openai, "draft_reply", fake_draft)
    out = await pipeline.draft_reply(rid, None, "final")
    assert out["source"] == "template" and validate_reply(out["text"]) == []
    calls = await get_calls(rid)
    assert calls[0]["error_code"] == "validator" and not calls[0]["ok"] and calls[0]["tokens_in"] == 800 and float(calls[0]["cost_usd"]) > 0

    good = {"text": "민원 내용을 확인했습니다. 담당자가 살펴보고 있습니다.", "text_ko": ""}

    async def fake_good(masked, category, action, lang, kind, timeout_s):
        assert "010" not in masked
        return openai.WriterResult(good, 800, 100, 900, "gpt-6-luna")

    monkeypatch.setattr(openai, "draft_reply", fake_good)
    out2 = await pipeline.draft_reply(rid, None, "final")
    assert out2["source"] == "luna" and out2["text"] == good["text"]


async def test_draft_reply_live_timeout_and_budget_fall_back(make_report, monkeypatch):
    monkeypatch.setenv("AI_MODE", "live")
    rid = await make_report(f"{rand_word()} 음악이 시끄러워요", category="noise")
    calls = {"n": 0}

    async def fake_draft(*a, **k):
        calls["n"] += 1
        raise AiCallError("timeout")

    monkeypatch.setattr(openai, "draft_reply", fake_draft)
    monkeypatch.setattr(budget, "ok", lambda env, est: _true())
    assert (await pipeline.draft_reply(rid, None))["source"] == "template" and calls["n"] == 1
    monkeypatch.setattr(budget, "ok", lambda env, est: _false())
    assert (await pipeline.draft_reply(rid, None))["source"] == "template" and calls["n"] == 1  # 예산 초과: 호출 안 함
    assert "budget" in [c["error_code"] for c in await get_calls(rid)]


async def _false():
    return False
