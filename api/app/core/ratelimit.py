"""속도 제한. POST는 DB(app.rl_hit, 여러 인스턴스에서 정확), GET은 인스턴스 메모리 고정 창(SPEC 3-5)."""
from __future__ import annotations

import time

from fastapi import Request

from app.core import appsettings
from app.core.errors import ApiError
from app.core.http import TEAM_COOKIE, client_ip, key_hash, team_cookie_ok

_mem: dict[str, list[float]] = {}  # key -> [window_start, count]
_blocked_mem = {"count": 0}


def mem_hit(key: str, limit: int, window_s: int) -> tuple[bool, int]:
    """(허용 여부, retry_after_s)."""
    now = time.time()
    ws = now - (now % window_s)
    rec = _mem.get(key)
    if rec is None or rec[0] != ws:
        if len(_mem) > 20000:  # 메모리 보호
            _mem.clear()
        rec = [ws, 0]
        _mem[key] = rec
    rec[1] += 1
    if rec[1] > limit:
        return False, max(1, int(ws + window_s - now))
    return True, 0


def enforce_mem(request: Request, scope: str, limit: int, window_s: int, per: str = "ip", fallback: str | None = None) -> None:
    """per='device': 기기 쿠키로 센다. 쿠키가 없으면 fallback(예: 접수번호)으로 센다.
    행사장 와이파이는 모두 한 IP라 이 경로에는 IP 한도를 두지 않는다."""
    did = request.cookies.get("dalbit_did")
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


async def report_limits(request: Request) -> tuple[list[tuple[str, int, int]], str]:
    """접수 속도 제한 목록 [(키, 창(초), 한도)]와 프로필 이름. 팀 기기는 제외(빈 목록)."""
    rl = await appsettings.get("rate_limit", {}) or {}
    profile = rl.get("profile", "normal")
    cfg = rl.get(profile) or rl.get("normal") or {"device_10m": 3, "device_day": 10, "ip_10m": 60}
    if team_cookie_ok(request.cookies.get(TEAM_COOKIE)):
        return [], profile
    ip = key_hash(client_ip(request))
    lims = [(f"ip:{ip}", 600, int(cfg["ip_10m"]))]
    did = request.cookies.get("dalbit_did")
    if did:
        h = key_hash(did)
        lims += [(f"dev:{h}", 600, int(cfg["device_10m"])), (f"devday:{h}", 86400, int(cfg["device_day"]))]
    return lims, profile
