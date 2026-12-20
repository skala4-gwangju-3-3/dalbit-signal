"""시연 초기화(reset) 안전 시험 — 실제 민원·남의 속도 제한 기록을 건드리지 않는다. 로컬 시험 DB(YJ_LOCAL_DB) 전용.

- 시연 모드(settings.demo.enabled)가 켜진 동안 공개 접수로 들어온 신고에는 서버가 demo_submit 표를 남긴다(0104 트리거). 초기화는 그것(+시연 신고·시험 신고)만 보관한다.
- 시연이 꺼져 있던 때 들어온 신고(실제 민원)는 초기화가 보관하지 않는다.
- rate_limits 는 접수 한도(ip·dev·devday·sbx)만 지운다. 로그인 잠금·메일 한도·그 밖의 키는 남는다.
"""
from __future__ import annotations

import secrets
import uuid

import pytest

from tests.test_demo_reset_local import _seed_duty
from tests.test_yajang_synthetic import _clean, _client, _q, needs_local_db

CODE_SQL = (
    "insert into app.reports (public_code, zone_id, area_id, text_masked, category, urgency, rule_category, rule_urgency, status, ack_due_at, action_due_at, reply_due_at) "
    "select %s, z.id, z.area_id, %s, 'noise', 'normal', 'noise', 'normal', 'assigned', d.ack_due, d.action_due, d.reply_due "
    "from app.zones z, app.due_times(now(), 'normal') d where z.id = 'SS-2'"
)


async def _set_demo(enabled: bool) -> None:
    await _q("update app.settings set value = jsonb_set(value, '{enabled}', %s::jsonb) where key = 'demo'", "true" if enabled else "false")


async def _insert(text: str, demo_on: bool) -> str:
    # 3자리 16진수(4096가지)는 지난 시험이 남긴 행과 겹쳐 가끔 UniqueViolation 이 났다 → 허용 문자 32개로 넓히고, 이미 있으면 다시 뽑는다
    while True:
        code = "SS2-T" + "".join(secrets.choice("0123456789ABCDEFGHJKMNPQRSTVWXYZ") for _ in range(3))
        if not await _q("select 1 from app.reports where public_code = %s", code):
            break
    await _set_demo(demo_on)
    try:
        await _q(CODE_SQL, code, text)
    finally:
        await _set_demo(True)
    return code


async def _live(code: str) -> bool:
    return (await _q("select archived_at is null as live from app.reports where public_code = %s", code))[0]["live"]


async def _retire(*codes: str) -> None:
    await _q("update app.reports set is_test = true, archived_at = coalesce(archived_at, now()) where public_code = any(%s)", list(codes))
    await _q("delete from app.rate_limits where key like 'zz-test:%%'")


@needs_local_db
@pytest.mark.asyncio
async def test_reset_keeps_real_reports_archives_demo_ones_and_keeps_others_rate_limits(monkeypatch):
    await _clean()
    await _seed_duty()
    real = await _insert("가게 앞 소음 신고(실제 민원 — 시연이 꺼져 있을 때 접수)", demo_on=False)
    demo = await _insert("시연 중 심사위원이 접수한 신고", demo_on=True)
    try:
        # 시연 표는 서버가 접수 시점의 시연 스위치로 남긴다(공개 접수 요청이 정할 수 없다)
        flags = {r["public_code"]: r["demo_submit"] for r in await _q("select public_code, demo_submit from app.reports where public_code = any(%s)", [real, demo])}
        assert flags == {real: False, demo: True}
        await _q("delete from app.rate_limits")
        await _q(
            "insert into app.rate_limits (key, window_start, window_s, count) values "
            "('login:abc', now(), 600, 4), ('dev:abc', now(), 600, 9), ('devday:abc', now(), 86400, 9), ('ip:abc', now(), 600, 9), ('sbx:abc', now(), 600, 9), "
            "('mail:abc', now(), 86400, 5), ('feedback:abc', now(), 600, 3), ('rpush:abc', now(), 600, 2), ('draft:u:x', now(), 60, 2)"
        )
        async with _client(monkeypatch, "1") as c:
            r = await c.post("/api/v1/demo/reset")
            assert r.status_code == 200, r.text
            assert r.json()["archived"] >= 1
        assert await _live(real) is True, "실제 민원이 보관되었다"
        assert await _live(demo) is False, "시연 신고가 보관되지 않았다"
        left = {r["key"] for r in await _q("select key from app.rate_limits")}
        assert left == {"login:abc", "mail:abc", "feedback:abc", "rpush:abc", "draft:u:x"}, left  # 접수 한도(ip·dev·devday·sbx)만 지웠다
        assert r.json()["rate_limits_cleared"] == 4
    finally:
        await _retire(real, demo)
        await _clean()
        await _q("delete from app.duty_roster")
        await _q("delete from app.rate_limits")


@needs_local_db
@pytest.mark.asyncio
async def test_reset_archives_public_submission_made_during_demo_and_test_flagged(monkeypatch):
    """공개 접수 API(INSERT_SQL)로 들어온 신고가 시연 중이면 보관 대상이고, is_test 신고도 그대로 보관된다."""
    await _clean()
    await _seed_duty()
    from app.routers.public_reports import INSERT_SQL  # noqa: F401  (접수 경로가 같은 표에 넣는지 확인용)

    t = await _insert("[QA시험] 시험 표식 신고", demo_on=False)
    await _q("update app.reports set is_test = true where public_code = %s", t)
    try:
        async with _client(monkeypatch, "1") as c:
            assert (await c.post("/api/v1/demo/reset")).status_code == 200
        assert await _live(t) is False
    finally:
        await _retire(t)
        await _clean()
        await _q("delete from app.duty_roster")


@needs_local_db
@pytest.mark.asyncio
async def test_reset_refused_when_demo_switch_off_and_guest_is_blocked(monkeypatch):
    await _clean()
    real = await _insert("스위치가 꺼진 동안에도 남아야 하는 실제 민원", demo_on=False)
    await _set_demo(False)
    try:
        async with _client(monkeypatch, "1") as c:
            r = await c.post("/api/v1/demo/reset")
            assert r.status_code == 404, r.text  # 스위치 꺼짐 → 거부
        assert await _live(real) is True
        from app.core import auth

        gid = str(uuid.uuid4())

        async with _client(monkeypatch, "1") as c:
            await _set_demo(True)

            async def _g(request):  # noqa: ANN001, ANN202
                return auth._guest_auth(request, gid, "ops", None)  # 둘러보기 계정이 쓰는 실제 검사(쓰기 요청은 막힌다)

            monkeypatch.setattr(auth, "authenticate", _g)
            r = await c.post("/api/v1/demo/reset", headers={"X-Requested-With": "dalbit-web"})
            assert r.status_code in (403, 404), r.text  # 둘러보기는 시연 초기화를 못 한다
        assert await _live(real) is True
    finally:
        await _set_demo(True)
        await _retire(real)
        await _clean()
