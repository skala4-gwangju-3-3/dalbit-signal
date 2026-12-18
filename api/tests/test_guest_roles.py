"""둘러보기 역할별(가게·당번·운영·자치구) 범위·쓰기 차단, 신고자 상태 링크 null, 시연 초기화 근무 칸 정리. DB 없이 돈다."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.core import auth
from app.core.errors import ApiError
from app.domain.reports import view
from tests.contract import spec
from tests.test_guest_view import CSRF, _Req

STORE = str(uuid.uuid4())


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SESSION_ENC_KEY", "test-only-session-key-p21")
    monkeypatch.setenv("STATUS_TOKEN_SECRET", "test-only-status-secret")
    monkeypatch.setenv("DEVICE_HASH_SECRET", "test-only-device-secret")


def _login(role: str):
    gid = str(uuid.uuid4())
    sess = auth.unseal_session(auth.seal_guest(gid, role, STORE if role == "merchant" else None))
    assert sess is not None
    return auth._guest_auth(_Req("GET", "/api/v1/me"), sess["guest"], sess["role"], sess.get("store"))


@pytest.mark.parametrize("role", ["merchant", "duty", "ops", "gu"])
def test_every_guest_role_is_read_only_and_scoped(role):
    p = _login(role)
    assert p.read_only and p.role == role
    if role == "merchant":
        assert str(p.store_id) == STORE and set(p.area_ids) == {"seongsu-cafe", "kondae"}
        sql, prm = view.scope_sql(p)
        assert "store_ids" in sql and prm == [p.store_id]  # 가게 둘러보기는 시연 가게 A 의 신고만
    elif role == "duty":
        assert p.store_id is None and set(p.area_ids) == set(auth.GUEST_DUTY_AREAS)
    else:
        assert p.store_id is None and len(p.area_ids) >= 5


@pytest.mark.parametrize("role", ["merchant", "duty", "ops", "gu"])
def test_every_guest_role_blocks_all_writes(role):
    gid = str(uuid.uuid4())
    for method, path in (
        ("POST", "/api/v1/reports/x/ack"), ("POST", "/api/v1/reports/x/reply"), ("POST", "/api/v1/actions/x/done"),
        ("POST", "/api/v1/notifications/1/read"), ("POST", "/api/v1/push/test"), ("PUT", "/api/v1/duty/roster"),
        ("POST", "/api/v1/demo/reset"), ("POST", "/api/v1/auth/login"),
    ):
        with pytest.raises(ApiError) as e:
            auth._guest_auth(_Req(method, path, CSRF), gid, role, STORE if role == "merchant" else None)
        assert e.value.status == 403 and e.value.message == auth.READ_ONLY_MSG, (role, path)
    assert auth._guest_auth(_Req("POST", "/api/v1/auth/logout", CSRF), gid, role, STORE if role == "merchant" else None).read_only


def test_merchant_guest_without_store_and_unknown_role_are_rejected():
    gid = str(uuid.uuid4())
    for role, store in (("merchant", None), ("merchant", "not-a-uuid"), ("admin", None), ("", None)):
        with pytest.raises(ApiError) as e:
            auth._guest_auth(_Req("GET", "/api/v1/me"), gid, role, store)
        assert e.value.status == 401, (role, store)


def test_old_cookie_without_role_is_ops():
    from cryptography.fernet import Fernet  # noqa: F401

    gid = str(uuid.uuid4())
    sealed = auth._fernet().encrypt(b'{"guest": "%s"}' % gid.encode()).decode()
    sess = auth.unseal_session(sealed)
    assert sess is not None and str(sess.get("role") or "ops") == "ops"


def test_tampered_cookie_is_rejected():
    c = auth.seal_guest(str(uuid.uuid4()), "duty")
    assert auth.unseal_session(c[:-4] + ("AAAA" if not c.endswith("AAAA") else "BBBB")) is None


def test_guest_login_request_accepts_only_known_roles():
    from pydantic import ValidationError

    from app.routers.auth_me import GuestLoginRequest

    assert GuestLoginRequest().role == "ops"
    assert GuestLoginRequest(role="gu").role == "gu"
    for bad in ({"role": "admin"}, {"role": "ops", "store_id": STORE}):
        with pytest.raises(ValidationError):
            GuestLoginRequest(**bad)


def _row(**kw: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    base = {"id": uuid.uuid4(), "public_code": "SS2-D3M0", "zone_id": "SS-2", "zone_name": "x", "area_id": "seongsu-cafe", "status": "assigned",
            "category": "noise", "urgency": "normal", "summary_ko": "s", "ai_source": "rule", "ai_confidence": None, "needs_review": False,
            "review_reasons": [], "is_flagged": False, "emergency_notice": False, "created_at": now, "updated_at": now,
            "ack_due_at": now, "action_due_at": now, "reply_due_at": now, "acked_at": None, "resolved_at": None, "replied_at": None,
            "ack_remaining_s": 10, "action_remaining_s": 10, "reply_remaining_s": 10, "store_count": 1, "group_id": None, "group_size": 1,
            "is_demo_case": True, "demo_shift_min": 0, "is_synthetic": False, "lang": "ko"}
    return base | kw


def test_demo_status_path_hidden_for_guest_only():
    staff = auth.Principal(uuid.uuid4(), "ops", "x", None, [], "cookie")
    assert view.core(_row(), staff)["demo_status_path"].startswith("/s/SS2-D3M0?t=")
    for role in ("ops", "gu", "duty", "merchant"):
        assert view.core(_row(), _login(role))["demo_status_path"] is None


def test_openapi_documents_guest_role_and_null_status_path():
    op = spec()["paths"]["/api/v1/auth/guest"]["post"]
    assert op["requestBody"]["content"]["application/json"]["schema"]["properties"]["role"]["enum"] == ["merchant", "duty", "ops", "gu"]
    assert "둘러보기" in spec()["components"]["schemas"]["ReportCore"]["properties"]["demo_status_path"]["description"]


class _Cur:
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def executemany(self, sql, rows): self.log.append(("many", sql, rows))


class _Conn:
    def __init__(self) -> None:
        self.log: list[tuple[str, str, Any]] = []

    async def execute(self, sql: str, params: Any = None):
        self.log.append(("one", sql, params))

        class R:
            async def fetchone(s): return {"n": 0}
            async def fetchall(s):
                if "from app.profiles" in sql:
                    return [{"user_id": "11111111-1111-1111-1111-111111111111"}]
                return []  # 사람이 쓴 칸·지울 칸 없음
        return R()

    def cursor(self):
        c = _Cur()
        c.log = self.log
        return c


@pytest.mark.anyio
async def test_rebuild_demo_roster_deletes_only_non_human_rows_before_inserting(monkeypatch):
    from app.routers import demo

    async def fake_get(key: str, default: Any = None):
        return {"primary": "11111111-1111-1111-1111-111111111111", "backup": None}

    monkeypatch.setattr(demo.appsettings, "get", fake_get)
    conn = _Conn()
    n = await demo.rebuild_demo_roster(conn, None, now=datetime(2026, 12, 18, 12, 21, 30, tzinfo=UTC))
    assert n == 2
    sqls = [s for _, s, _ in conn.log]
    deletes = [i for i, s in enumerate(sqls) if s.startswith("delete from app.duty_roster")]
    inserts = [i for i, s in enumerate(sqls) if s.startswith("insert into app.duty_roster")]
    assert deletes and inserts and max(deletes) < min(inserts)  # 먼저 지우고 나서 넣는다
    # 지우는 문장은 모두 '사람이 쓴 칸(roster_changes put)'을 빼고 지운다 — 짧은 토막 정리도 마찬가지
    assert all("reason = 'put'" in sqls[i] and "not exists" in sqls[i] for i in deletes)
    assert any("interval '15 minutes'" in sqls[i] for i in deletes)
