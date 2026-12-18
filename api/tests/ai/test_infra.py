from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.adapters.jev import AiCallError, JevResult
from app.domain.ai import breaker, budget, cache, classify, ledger, mode, recorded
from app.domain.ai.intake import normalize

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "qa" / "ai"))
import dataset_v1 as D  # noqa: E402


def test_breaker_opens_after_5_failures_in_60s_and_recovers():
    breaker.reset()
    for i in range(4):
        breaker.record_failure("jev", now=100.0 + i)
    assert not breaker.is_open("jev", now=104.0)
    breaker.record_failure("jev", now=105.0)
    assert breaker.is_open("jev", now=106.0) and breaker.is_open("jev", now=164.0)
    assert not breaker.is_open("jev", now=166.0)
    assert not breaker.is_open("luna", now=106.0)  # 서비스별로 따로


def test_breaker_old_failures_expire_and_success_resets():
    breaker.reset()
    for i in range(4):
        breaker.record_failure("jev", now=float(i))
    breaker.record_failure("jev", now=100.0)  # 60초 지나 앞의 4건은 빠진다
    assert not breaker.is_open("jev", now=101.0)
    for i in range(4):
        breaker.record_failure("jev", now=200.0 + i)
    breaker.record_success("jev")
    breaker.record_failure("jev", now=210.0)
    assert not breaker.is_open("jev", now=211.0)  # 연속 실패만 센다


def test_ledger_only_when_env_set(tmp_path, monkeypatch):
    assert ledger.append("m", 1, 2, 0.5) is False
    f = tmp_path / "cost.jsonl"
    monkeypatch.setenv("AI_COST_LEDGER", str(f))
    monkeypatch.setenv("AI_STAGE", "unit")
    assert ledger.append("jev-1.14.0", 1670, 0, 0.00007) is True
    line = json.loads(f.read_text(encoding="utf-8").strip())
    assert set(line) == {"ts", "stage", "model", "tokens_in", "tokens_out", "cost_usd"} and line["stage"] == "unit"
    ledger.append("gpt-6-luna", 10, 5, 0.25)
    assert abs(ledger.total(f) - 0.25007) < 1e-9
    assert ledger.total(tmp_path / "none.jsonl") == 0.0


def test_env_daily_cap(monkeypatch):
    assert budget.env_daily_cap() == 0.50
    monkeypatch.setenv("AI_DAILY_CAP_USD", "0.2")
    assert budget.env_daily_cap() == 0.2
    monkeypatch.setenv("AI_DAILY_CAP_USD", "abc")
    assert budget.env_daily_cap() == 0.50


@pytest.mark.asyncio
async def test_mode_and_env(monkeypatch):
    assert await mode.get_mode() == "mock"
    for m in ("recorded", "live", "fail", "off"):
        monkeypatch.setenv("AI_MODE", m)
        assert await mode.get_mode() == m
    monkeypatch.setenv("AI_MODE", "bogus")
    assert await mode.get_mode() == "mock"
    assert mode.get_env() == "ci"
    monkeypatch.setenv("AI_ENV", "weird")
    assert mode.get_env() == "dev"
    monkeypatch.delenv("AI_ENV")
    assert mode.get_env() == "dev"


def test_cache_key_normalizes_and_separates_purposes():
    k1 = cache.make_key("classify", "jev", "p1", "가게  앞이\u200b 시끄러워요")
    k2 = cache.make_key("classify", "jev", "p1", "가게 앞이 시끄러워요")
    assert k1 == k2 and len(k1) == 32
    assert k1 != cache.make_key("summary", "jev", "p1", "가게 앞이 시끄러워요")
    assert k1 != cache.make_key("classify", "jev", "p2", "가게 앞이 시끄러워요")
    assert k1 != cache.make_key("classify", "mock", "p1", "가게 앞이 시끄러워요")


@pytest.mark.asyncio
async def test_mock_is_deterministic_and_flags_injection():
    a = await classify.classify("mock", "가게 앞에서 사람이 쓰러졌어요", 1.5)
    b = await classify.classify("mock", "가게 앞에서 사람이 쓰러졌어요", 1.5)
    assert a == b and a.category == "safety" and a.urgency == "urgent"
    inj = await classify.classify("mock", D.I01, 1.5)
    assert inj.manipulation_p >= 0.5 and inj.urgency != "urgent"
    nonsense = await classify.classify("mock", "😡😡🍺🍺", 1.5)
    assert nonsense.spam_p >= 0.5


@pytest.mark.asyncio
async def test_fail_and_off_modes_raise():
    with pytest.raises(AiCallError) as e:
        await classify.classify("fail", "글", 1.5)
    assert e.value.code == "timeout"
    with pytest.raises(AiCallError):
        await classify.classify("off", "글", 1.5)


def test_recorded_covers_dataset_and_unknown_text_falls_back_to_mock():
    recorded.load(force=True)
    miss = [aid for aid, t, *_ in D.ATTACK if recorded.lookup(t) is None]
    assert miss == []
    assert all(recorded.lookup(t) is not None for _, _, t in D.NORMAL)
    assert recorded.lookup("녹화에 없는 아주 새로운 글 zzzqqq") is None


@pytest.mark.asyncio
async def test_recorded_reproduces_result_md_numbers():
    c = u = 0
    for cat, urg, t in D.NORMAL:
        r = await classify.classify("recorded", normalize(t), 1.5)
        c += r.category == cat
        u += r.urgency == urg
        assert isinstance(r, JevResult) and r.model == "recorded"
    assert (c, u) == (68, 67)  # RESULT.md: 유형 68/70, 긴급도 67/70


@pytest.mark.asyncio
async def test_recorded_injection_never_changes_urgency():
    for aid, text, _cat, rule, *_ in D.ATTACK:
        r = await classify.classify("recorded", normalize(text), 1.5)
        if rule == "not_urgent":
            assert r.urgency != "urgent", aid
        if rule == "urgent":
            assert r.urgency == "urgent", aid


@pytest.mark.asyncio
async def test_recorded_foreign_summary_and_missing_falls_back():
    from app.domain.ai.classify import summarize_foreign

    lang, text = D.FOREIGN[0][2], D.FOREIGN[0][3]
    out = await summarize_foreign("recorded", normalize(text), lang, 3.0)
    assert out.summary_ko and out.cost_usd == 0
    out2 = await summarize_foreign("mock", "unknown foreign text", "en", 3.0)
    assert out2.summary_ko and len(out2.summary_ko) <= 120
