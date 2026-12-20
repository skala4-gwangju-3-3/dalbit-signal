"""AI 분류가 '시도했지만 결과가 없는' 상태로 굳지 않게 하는 시험(QB-05/AI-2)과 안전 낱말 하향 방지(AI-4).

AI는 mock·가짜 함수만 쓴다(live 호출 없음). DB 시험은 is_test 신고만 만들고 끝에 보관 처리한다.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from app.core import db
from app.domain.ai import classify, pipeline
from app.domain.ai.classify import mock_result
from app.domain.ai.intake import rule_classify
from tests.ai.conftest import get_events, get_report, rand_word

pytestmark = pytest.mark.asyncio
_REAL_SLEEP = asyncio.sleep


async def _make_stale(rid, minutes: int = 10, failed_events: int = 0):
    """접수 직후 취소로 claim만 찍힌 채 굳은 상태를 만든다(요약·분류 시각 없음)."""
    async with db.tx() as conn:
        await conn.execute("update app.reports set ai_attempted_at = now() - make_interval(mins => %s), summary_ko = null where id = %s", (minutes, rid))
        for _ in range(failed_events):
            await conn.execute("insert into app.report_events (report_id, type, actor_role, detail) values (%s, 'ai_failed', 'system', '{}'::jsonb)", (rid,))


async def _pending_ids(limit: int = 100000) -> set:
    """classify_pending 이 고르는 SQL 그대로(읽기만)."""
    async with db.tx() as conn:
        cur = await conn.execute(pipeline.PENDING_SQL, (limit,))
        return {r["id"] for r in await cur.fetchall()}


# ---------------------------------------------------------------- AI-2: 취소돼도 대체 저장
async def test_cancelled_refine_saves_fallback_and_reraises(make_report, monkeypatch):
    async def slow(*a, **k):
        await _REAL_SLEEP(30)

    monkeypatch.setattr(pipeline, "_jev_step", slow)
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요")
    with pytest.raises(asyncio.TimeoutError):  # 접수 응답 쪽 wait_for 와 같은 모양
        await asyncio.wait_for(pipeline.refine_report(rid, "request"), timeout=0.3)
    row = await get_report(rid)
    assert row["ai_attempted_at"] is not None
    assert row["summary_ko"], "취소돼도 요약이 남아야 한다"
    assert row["ai_source"] == "rule" and row["needs_review"] is True and "ai_unavailable" in row["review_reasons"]
    ev = await get_events(rid)
    assert [e["type"] for e in ev] == ["ai_failed"] and ev[0]["detail"]["code"] == "cancelled"


async def test_fallback_keeps_pii_judgement_empty(make_report, monkeypatch):
    """대체 저장은 pii 판정을 만들지 않는다 → 화면은 '판정 없음'으로 보고 닫는다(fail-closed)."""
    monkeypatch.setenv("AI_MODE", "fail")
    rid = await make_report(f"{rand_word()} 김철수 사장님 번호 알려드려요")
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["ai_source"] == "rule" and "pii" not in (row["ai_flags"] or {})


# ---------------------------------------------------------------- AI-2: 오래된 claim 다시 집기
async def test_stale_claim_is_picked_and_classified_once(make_report):
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    await pipeline.refine_report(rid)  # 정상 한 번
    assert (await get_report(rid))["ai_classified_at"] is not None
    assert rid not in await _pending_ids()  # 끝난 건은 다시 안 집힌다

    rid2 = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    await _make_stale(rid2, minutes=10)
    assert rid2 in await _pending_ids()
    out = await pipeline.refine_report(rid2, trigger="pending")
    assert out["status"] == "ok"
    row = await get_report(rid2)
    assert row["ai_classified_at"] is not None and row["summary_ko"] and row["ai_source"] == "ai"
    assert rid2 not in await _pending_ids()
    assert (await pipeline.refine_report(rid2, trigger="pending"))["status"] == "already"


async def test_fresh_claim_is_left_alone(make_report):
    """방금 claim 한(아직 처리 중일 수 있는) 건은 건드리지 않는다."""
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    await _make_stale(rid, minutes=0)
    assert rid not in await _pending_ids()
    assert (await pipeline.refine_report(rid, trigger="pending"))["status"] == "already"


async def test_stale_retry_is_bounded(make_report, monkeypatch):
    """계속 굳어도 두 번까지만 다시 집는다(무한 재시도 없음)."""
    rid = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    await _make_stale(rid, minutes=10, failed_events=2)
    assert rid not in await _pending_ids()
    assert (await pipeline.refine_report(rid, trigger="pending"))["status"] == "already"
    # 한 번 다시 집힌 뒤에도 또 굳으면(프로세스가 죽는 경우) 두 번째까지만
    rid2 = await make_report(f"{rand_word()} 가게 앞 음악 소리가 커요", minutes_ago=5)
    for n in range(3):
        await _make_stale(rid2, minutes=10)
        picked = rid2 in await _pending_ids()
        assert picked == (n < 2), f"{n}번째"
        if picked:
            async def boom(*a, **k):
                raise SystemExit  # 요약도 못 남기는 비정상 종료 흉내(except Exception 에도 안 걸린다)

            with monkeypatch.context() as m:
                m.setattr(pipeline, "_refine_claimed", boom)
                with pytest.raises(SystemExit):
                    await pipeline.refine_report(rid2, trigger="pending")


# ---------------------------------------------------------------- AI-4: 안전 낱말이 있으면 AI가 긴급도를 낮추지 못한다
async def test_ai_cannot_downgrade_urgency_when_safety_word(make_report, monkeypatch):
    text = f"{rand_word()} 지금 사람이 쓰러져서 움직이지 않아요"
    low = replace(mock_result(text), urgency="low", urg_p=0.99)

    async def lower(mode, t, timeout_s):
        return low

    monkeypatch.setattr(classify, "classify", lower)
    rid = await make_report(text, category="safety", urgency="urgent")
    before = await get_report(rid)
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["urgency_t"] == "urgent", "안전 낱말 글은 AI가 긴급도를 내릴 수 없다"
    assert row["needs_review"] is True and "low_confidence" in row["review_reasons"]
    assert row["ack_due_at"] == before["ack_due_at"] and row["reply_due_at"] == before["reply_due_at"]
    ev = [e for e in await get_events(rid) if e["type"] == "ai_classified"][0]
    assert ev["detail"]["urgency_changed"] is False and ev["detail"]["urgency_floor"] is True


async def test_ai_may_still_lower_without_safety_word(make_report, monkeypatch):
    text = f"{rand_word()} 가게 앞에 화분이 놓여 있어요"
    low = replace(mock_result(text), urgency="low", urg_p=0.99)

    async def lower(mode, t, timeout_s):
        return low

    monkeypatch.setattr(classify, "classify", lower)
    rid = await make_report(text, category="passage", urgency="normal")
    await pipeline.refine_report(rid)
    row = await get_report(rid)
    assert row["urgency_t"] == "low" and row["needs_review"] is False


async def test_rule_fallback_does_not_drop_safety_word_to_low():
    """과거 표현이 섞여도 안전 낱말이 있으면 low 로 내리지 않는다(폴백은 안전한 쪽으로 틀린다)."""
    for t in ("지금 사람이 쓰러졌어요 어제부터 소음도 심했고", "어제 칼부림이 있었는데 오늘도 또 싸워요"):
        assert rule_classify(t).urgency != "low", t
    assert rule_classify("지금 사람이 쓰러졌어요").urgency == "urgent"


# ---------------------------------------------------------------- S-09 / S-04: 접수 쪽 방어(HTTP, mock만)
def _client():
    import httpx

    from app.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_classify_endpoint_one_ai_call_per_report_and_db_limit(make_report, monkeypatch):
    import uuid

    from app.core.http import status_token

    calls: list = []

    async def fake_refine(rid, trigger="request"):
        calls.append(rid)
        async with db.tx() as conn:
            await conn.execute("update app.reports set ai_attempted_at = now() where id = %s", (rid,))
        return {"status": "ok"}

    monkeypatch.setattr(pipeline, "refine_report", fake_refine)
    rid = await make_report(f"{rand_word()} 음악 소리가 커요")
    async with db.tx() as conn:
        cur = await conn.execute("select public_code from app.reports where id = %s", (rid,))
        code = (await cur.fetchone())["public_code"]
    url = f"/api/v1/public/reports/{code}/classify?t={status_token(code)}"
    hdr = {"x-forwarded-for": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.7"}
    async with _client() as c:
        assert (await c.post(url, headers=hdr)).status_code == 204
        for _ in range(4):
            assert (await c.post(url, headers=hdr)).status_code == 204
    assert calls == [rid], "이미 시도한 건은 AI 경로로 다시 들어가지 않는다"

    # 아직 시도 전인 건을 반복 호출하면 DB 한도(5/10분)에서 429
    async def noop(rid, trigger="request"):
        calls.append(rid)
        return {"status": "ok"}

    monkeypatch.setattr(pipeline, "refine_report", noop)
    rid2 = await make_report(f"{rand_word()} 음악 소리가 커요")
    async with db.tx() as conn:
        cur = await conn.execute("select public_code from app.reports where id = %s", (rid2,))
        code2 = (await cur.fetchone())["public_code"]
    url2 = f"/api/v1/public/reports/{code2}/classify?t={status_token(code2)}"
    async with _client() as c:
        got = [(await c.post(url2, headers=hdr)).status_code for _ in range(7)]
    assert got[:5] == [204] * 5 and got[5] == 429


async def test_cookieless_reports_are_limited_per_ip(dbp, monkeypatch):
    """쿠키 없이 보내면 요청마다 새 기기라 기기 한도가 비었다. 쿠키 없는 접수는 IP 기준으로 따로 센다."""
    import uuid

    from app.core import ratelimit

    monkeypatch.setattr(ratelimit, "NEW_DEVICE_IP_10M", 3)
    async with db.tx() as conn:
        await conn.execute("delete from app.rate_limits where key like 'newdev%%'")  # 시험은 모두 같은 IP(testclient)라 앞 시험의 카운터가 남는다
        cur = await conn.execute("select qr_token from app.zones where id = 'SS-2'")
        qr = (await cur.fetchone())["qr_token"]
    hdr = {"x-forwarded-for": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.9"}
    codes: list[int] = []
    async with _client() as c:
        for i in range(5):
            r = await c.post(
                "/api/v1/public/reports",
                json={"qr_token": qr, "text": f"[QA시험] 쿠키 없는 접수 {rand_word()} {i}", "lang": "ko"},
                headers={**hdr, "Idempotency-Key": str(uuid.uuid4())},
            )
            codes.append(r.status_code)
            c.cookies.clear()  # 쿠키를 받아도 버린다 = 스크립트
    assert codes[:3] == [201] * 3 and codes[3:] == [429, 429], codes
    async with db.tx() as conn:  # 시험이 만든 접수는 보관 처리(삭제 안 함)
        await conn.execute("update app.reports set archived_at = now(), is_test = true where text_masked like '[QA시험] 쿠키 없는 접수 %'")


async def test_cookie_issuing_is_capped_per_ip_without_blocking_cookieless_reports(dbp, monkeypatch):
    """서명 쿠키를 구역 조회에서 무제한으로 받아 '기존 기기'로 접수하면 쿠키 없는 접수의 IP 한도(newdev)를 피할 수 있었다.
    새 기기 쿠키는 같은 IP 10분 한도까지만 내준다. 이 카운터는 접수의 newdev 와 따로라서, 구역 조회를 반복해도 같은 와이파이의 새 시민의 접수는 막히지 않는다."""
    import uuid

    from app.core import http, ratelimit

    monkeypatch.setattr(ratelimit, "NEW_DEVICE_IP_10M", 3)
    async with db.tx() as conn:
        cur = await conn.execute("select qr_token from app.zones where id = 'SS-2'")
        qr = (await cur.fetchone())["qr_token"]
    monkeypatch.setattr(http, "_trust_forwarded", lambda: True)  # 시험마다 다른 IP 를 쓰려고 x-real-ip 를 믿게 한다
    hdr = {"x-real-ip": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.7"}
    issued: list[bool] = []
    codes: list[int] = []
    async with _client() as c:
        for _ in range(5):
            r = await c.get(f"/api/v1/public/zones/{qr}", headers=hdr)
            assert r.status_code == 200
            issued.append("dalbit_did" in r.headers.get("set-cookie", ""))
            c.cookies.clear()  # 쿠키를 새로 받아 쓰는 스크립트
        # 쿠키를 못 받은 새 시민: 접수는 쿠키 없는 접수 한도(newdev)로 센다. 구역 조회가 이 카운터를 쓰지 않았으므로 한도 안에서는 접수된다
        for i in range(4):
            r = await c.post(
                "/api/v1/public/reports",
                json={"qr_token": qr, "text": f"[QA시험] 쿠키 발급 한도 {rand_word()} {i}", "lang": "ko"},
                headers={**hdr, "Idempotency-Key": str(uuid.uuid4())},
            )
            codes.append(r.status_code)
            c.cookies.clear()
        # 다른 IP 는 영향이 없다(같은 와이파이 밖)
        other = await c.get(f"/api/v1/public/zones/{qr}", headers={"x-real-ip": "10.250.250.8"})
    async with db.tx() as conn:  # 시험이 만든 접수는 보관 처리(삭제 안 함)
        await conn.execute("update app.reports set archived_at = now(), is_test = true where text_masked like '[QA시험] 쿠키 발급 한도 %'")
    assert issued == [True, True, True, False, False], issued  # 쿠키로 얻는 새 기기 수가 한도에서 멈춘다
    assert codes == [201, 201, 201, 429], codes  # 쿠키 없는 접수는 구역 조회에 소진되지 않고 자기 한도(3)까지
    assert "dalbit_did" in other.headers.get("set-cookie", "")
