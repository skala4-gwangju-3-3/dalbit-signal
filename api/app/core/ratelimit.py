"""속도 제한. POST는 DB(app.rl_hit, 여러 인스턴스에서 정확), GET은 인스턴스 메모리 고정 창."""
from __future__ import annotations

import time

from fastapi import Request

from app.core import appsettings
from app.core.errors import ApiError
from app.core.http import TEAM_COOKIE, client_ip, device_cookie, key_hash, team_cookie_ok

NEW_DEVICE_IP_10M = 20  # 새 기기: 같은 IP 10분 20대. 쿠키 없는 접수(newdev)와 쿠키 발급(newdevc)에 따로 적용
# (정상 사용자는 첫 접수 뒤 쿠키를 보낸다)

_mem: dict[str, list[float]] = {}  # key -> [window_start, count]
_blocked_mem = {"count": 0}


def mem_hit(key: str, limit: int, window_s: int) -> tuple[bool, int]:
    """(허용 여부, retry_after_s)."""
    now = time.time()
    ws = now - (now % window_s)
    rec = _mem.get(key)
    if rec is None or rec[0] != ws:
        if len(_mem) > 20000:  # 메모리 보호: 지난 창 기록만 지운다(전부 지우면 한도가 한꺼번에 풀린다)
            for k in [k for k, v in _mem.items() if v[0] + window_s <= now]:
                del _mem[k]
            if len(_mem) > 20000:  # 그래도 가득이면 가장 오래된 절반
                for k in sorted(_mem, key=lambda k: _mem[k][0])[: len(_mem) // 2]:
                    del _mem[k]
        rec = [ws, 0]
        _mem[key] = rec
    rec[1] += 1
    if rec[1] > limit:
        return False, max(1, int(ws + window_s - now))
    return True, 0


def enforce_mem(
    request: Request, scope: str, limit: int, window_s: int, per: str = "ip", fallback: str | None = None, ident: str | None = None
) -> None:
    """ident 를 주면 그 값으로 센다(예: 직원 계정 'u:<id>'). per='device': 기기 쿠키로 센다. 쿠키가 없으면 fallback(예: 접수번호)으로 센다.
    행사장 와이파이는 모두 한 IP라 이 경로에는 IP 한도를 두지 않는다."""
    if ident is None:
        did = device_cookie(request)
        if per == "device":
            ident = f"d:{did}" if did else f"f:{fallback or client_ip(request)}"
        else:
            ident = f"i:{client_ip(request)}"
    ok, retry = mem_hit(f"{scope}:{ident}", limit, window_s)
    if not ok:
        _blocked_mem["count"] += 1
        raise ApiError(429, "RATE_LIMITED", retry_after_s=retry, headers={"RateLimit-Limit": str(limit), "RateLimit-Remaining": "0"})


def blocked_mem_count() -> int:
    return _blocked_mem["count"]


def rl_headers(limit: int) -> dict[str, str]:
    """429에는 Retry-After(ApiError가 붙인다), RateLimit-Limit, RateLimit-Remaining."""
    return {"RateLimit-Limit": str(limit), "RateLimit-Remaining": "0"}


async def enforce_db(
    request: Request, scope: str, limit: int, window_s: int, per: str = "ip", fallback: str | None = None, ident: str | None = None
) -> None:
    """POST 한도는 DB(app.rl_hit)로 센다(여러 함수 인스턴스에서 정확해야 한다). 넘으면 429.
    per='device': 기기 쿠키(없으면 fallback), per='ip': 클라이언트 IP, ident를 주면 그 값(예: 사용자 id)."""
    from app.core import db  # 순환 import 피함

    if ident is None:
        did = device_cookie(request)
        ident = (f"d:{did}" if did else f"f:{fallback or client_ip(request)}") if per == "device" else f"i:{client_ip(request)}"
    async with db.tx() as conn:
        key = f"{scope}:{key_hash(ident)}"
        cur = await conn.execute("select allowed, retry_after_s from app.rl_hit(%s, %s, %s)", (key, window_s, limit))
        r = await cur.fetchone()
    if r is not None and not r["allowed"]:
        _blocked_mem["count"] += 1
        raise ApiError(429, "RATE_LIMITED", retry_after_s=max(1, int(r["retry_after_s"])), headers=rl_headers(limit))


async def report_limits(request: Request, did: str | None = None) -> tuple[list[tuple[str, int, int]], str]:
    """접수 속도 제한 목록 [(키, 창(초), 한도)]와 프로필 이름. 팀 기기는 제외(빈 목록).
    did: 이번 요청에서 새로 만든 기기 id(쿠키가 없던 기기). 없으면 요청 쿠키를 쓴다."""
    rl = await appsettings.get("rate_limit", {}) or {}
    profile = rl.get("profile", "normal")
    cfg = rl.get(profile) or rl.get("normal") or {"device_10m": 3, "device_day": 10, "ip_10m": 60}
    if team_cookie_ok(request.cookies.get(TEAM_COOKIE)):
        return [], profile
    ip = key_hash(client_ip(request))
    lims = [(f"ip:{ip}", 600, int(cfg["ip_10m"]))]
    did = did or device_cookie(request)
    if did:
        h = key_hash(did)
        lims += [(f"dev:{h}", 600, int(cfg["device_10m"])), (f"devday:{h}", 86400, int(cfg["device_day"]))]
    return lims, profile


def newdev_key(request: Request) -> str:
    """쿠키 없는 접수의 IP 카운터 키(접수 경로가 센다)."""
    return f"newdev:{key_hash(client_ip(request))}"


async def cookie_issue_allow(conn, request: Request) -> bool:
    """새 기기 쿠키를 내줘도 되는지: 같은 IP 10분 NEW_DEVICE_IP_10M 대까지. 넘으면 False 이고 호출한 쪽은 쿠키를 주지 않는다.
    접수 경로의 newdev 카운터와 키를 나눈다. 값이 싼 구역 조회로 접수 한도를 소진시켜
    같은 와이파이의 새 시민이 접수하지 못하게 하는 일을 막는다.
    쿠키로 얻을 수 있는 새 기기 수는 이 한도로, 쿠키 없는 접수는 newdev 한도로 따로 묶인다."""
    cur = await conn.execute("select allowed from app.rl_hit(%s, 600, %s)", (f"newdevc:{key_hash(client_ip(request))}", NEW_DEVICE_IP_10M))
    r = await cur.fetchone()
    return r is None or bool(r["allowed"])
