"""브랜치 이음새: core(L07)가 서명한 dalbit_did 쿠키를 demo 팀 기기 등록이 같은 방식으로 읽는지 (DB 없이)."""
from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace

from app.core.http import device_hash, sign_did
from app.routers import demo


class _Conn:
    def __init__(self, sink):
        self.sink = sink

    async def execute(self, sql, params=()):
        self.sink.append(params)


def _call(monkeypatch, cookie):
    sink: list = []

    @contextlib.asynccontextmanager
    async def fake_tx():
        yield _Conn(sink)

    async def on():
        return None

    monkeypatch.setattr(demo.db, "tx", fake_tx)
    monkeypatch.setattr(demo, "require_demo_on", on)
    req = SimpleNamespace(cookies={"dalbit_did": cookie} if cookie else {}, headers={}, url=SimpleNamespace(scheme="http"))
    p = SimpleNamespace(user_id="u1")
    asyncio.run(demo.demo_device(SimpleNamespace(label="폰"), req, p))
    return sink[0][0]


def test_team_device_hash_uses_verified_did_not_signed_cookie(monkeypatch):
    """접수가 쓰는 device_hash(did)와 같아야 같은 기기를 알아본다. 서명 붙은 쿠키 원문으로 해시하면 달라진다."""
    assert _call(monkeypatch, sign_did("abc123")) == device_hash("abc123")


def test_team_device_forged_cookie_falls_back_to_team_id(monkeypatch):
    """서명이 틀린 쿠키는 없는 것으로 본다(위조 값으로 남의 기기 해시를 등록할 수 없다)."""
    assert _call(monkeypatch, "abc123.deadbeefdeadbeef") == device_hash("team-u1-폰")
    assert _call(monkeypatch, None) == device_hash("team-u1-폰")
