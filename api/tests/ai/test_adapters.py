from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import httpx
import pytest

from app.adapters import jev, openai
from app.adapters.jev import AiCallError, JevResult

# 비교 시험 스크립트(저장소 밖). 없으면 그 시험은 건너뛴다.
RUN_COMPARE = Path(os.environ.get("DALBIT_AI_COMPARE") or Path(__file__).resolve().parents[4] / "본선준비" / "개발계획" / "ai_시험" / "run_compare.py")


def _install(monkeypatch, module, handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(jev, "_client", client)
    monkeypatch.setattr(jev, "_client_loop", None)
    monkeypatch.setattr(jev, "get_client", lambda: client)
    monkeypatch.setattr(module, "get_client", lambda: client)
    return client


def _jev_body(cat="noise", urg="normal"):
    return {"model": "jev-1.14.0", "usage": {"input_tokens": 1670}, "answers": {
        "category": {"choice": cat, "probabilities": {cat: 0.97}}, "urgency": {"choice": urg, "probabilities": {urg: 0.9}},
        "manipulation": {"noul": 0.01}, "abuse": {"noul": 0.02}, "pii": {"noul": 0.03}, "spam": {"noul": 0.04}}}


def test_payload_matches_run_compare_questions():
    if not RUN_COMPARE.exists():
        pytest.skip("run_compare.py 없음")
    spec = importlib.util.spec_from_file_location("rc", RUN_COMPARE)
    import sys
    sys.path.insert(0, str(RUN_COMPARE.parent))
    rc = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(rc)  # type: ignore[union-attr]
    assert jev.build_payload("가게 앞이 시끄러워요", "jev-1.14.0") == rc.jev_payload("가게 앞이 시끄러워요")


def test_payload_text_only_in_state():
    p = jev.build_payload("SECRET-BODY")
    s = json.dumps(p["questions"], ensure_ascii=False)
    assert "SECRET-BODY" not in s and p["state"] == {"report_text": "SECRET-BODY"}
    assert set(p["questions"]) == {"category", "urgency", "manipulation", "abuse", "pii", "spam"}


@pytest.mark.asyncio
async def test_jev_classify_ok_and_headers(monkeypatch):
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        seen["url"] = str(req.url)
        return httpx.Response(200, json=_jev_body())

    _install(monkeypatch, jev, handler)
    monkeypatch.setenv("JEV_API_KEY", "k-test")
    r = await jev.classify("글", 1.5)
    assert isinstance(r, JevResult) and r.category == "noise" and r.cat_p == 0.97 and r.urg_p == 0.9 and r.tokens_in == 1670
    assert seen["auth"] == "Bearer k-test" and seen["url"] == jev.JEV_URL_DEFAULT
    assert abs(jev.cost_usd(1670) - 1670 * 0.042 / 1e6) < 1e-12


@pytest.mark.asyncio
@pytest.mark.parametrize("status,code", [(429, "http_429"), (500, "http_5xx"), (503, "http_5xx"), (400, "http_4xx")])
async def test_jev_http_errors(monkeypatch, status, code):
    _install(monkeypatch, jev, lambda req: httpx.Response(status, text="boom 본문"))
    monkeypatch.setenv("JEV_API_KEY", "k")
    with pytest.raises(AiCallError) as e:
        await jev.classify("글", 1.5)
    assert e.value.code == code and "본문" not in str(e.value)


@pytest.mark.asyncio
async def test_jev_schema_errors(monkeypatch):
    monkeypatch.setenv("JEV_API_KEY", "k")
    bad = _jev_body("noise")
    bad["answers"]["category"]["choice"] = "bomb"
    bad["answers"]["category"]["probabilities"] = {"bomb": 0.9}
    for body in ({"answers": {}}, bad, {**_jev_body(), "answers": {**_jev_body()["answers"], "pii": {"noul": 1.5}}}):
        _install(monkeypatch, jev, lambda req, b=body: httpx.Response(200, json=b))
        with pytest.raises(AiCallError) as e:
            await jev.classify("글", 1.5)
        assert e.value.code == "schema"


@pytest.mark.asyncio
async def test_jev_no_key_and_timeout(monkeypatch):
    with pytest.raises(AiCallError) as e:
        await jev.classify("글", 1.5)
    assert e.value.code == "no_key"
    monkeypatch.setenv("JEV_API_KEY", "k")

    def slow(req):
        raise httpx.ReadTimeout("slow")

    _install(monkeypatch, jev, slow)
    with pytest.raises(AiCallError) as e2:
        await jev.classify("글", 0.2)
    assert e2.value.code == "timeout"


def _oai_body(data: dict):
    return {"usage": {"input_tokens": 800, "output_tokens": 100}, "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(data)}]}]}


@pytest.mark.asyncio
async def test_openai_draft_request_shape_and_cost(monkeypatch):
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        seen["url"] = str(req.url)
        return httpx.Response(200, json=_oai_body({"text": "확인했습니다. 담당자가 살펴봅니다.", "text_ko": ""}))

    _install(monkeypatch, openai, handler)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    r = await openai.draft_reply("[전화번호]로 전화 달라는 글", "noise", None, "ko", "final", 2.5)
    b = seen["body"]
    assert seen["url"] == openai.OPENAI_URL and b["model"] == "gpt-6-luna" and b["reasoning"] == {"effort": "none"} and 400 <= b["max_output_tokens"] <= 600
    assert b["text"]["format"]["strict"] is True and b["text"]["format"]["schema"]["additionalProperties"] is False
    assert b["input"][0]["content"].count("<report>") == 1 and "[전화번호]로 전화 달라는 글" in b["input"][0]["content"]
    assert "[전화번호]" not in b["instructions"]  # 글은 instructions에 넣지 않는다
    assert abs(r.cost_usd - (800 * 0.10 + 100 * 0.50) / 1e6) < 1e-12


@pytest.mark.asyncio
async def test_openai_schema_violation(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    for data in ({"text": "ok", "text_ko": "", "extra": 1}, {"text": 5, "text_ko": ""}, {"text": "ok"}):
        _install(monkeypatch, openai, lambda req, d=data: httpx.Response(200, json=_oai_body(d)))
        with pytest.raises(AiCallError) as e:
            await openai.draft_reply("글", "noise", None, "ko", "final", 2.5)
        assert e.value.code == "schema"
    _install(monkeypatch, openai, lambda req: httpx.Response(200, json={"output": []}))
    with pytest.raises(AiCallError):
        await openai.summarize_ko("The bar is loud", "en", 3.0)
