#!/usr/bin/env python3
"""운영 DB 가드 — 시험·QA·부하 도구가 셸에 남은 운영 접속 정보로 운영 DB에 붙지 않게 한다(감사 M10b).

규칙은 api/tests/conftest.py 와 같다(그쪽은 pytest 안에서 쓰는 판, 이쪽은 qa/·loadtest/ 에서 쓰는 판).
  - DATABASE_URL 이 있으면 그 호스트가, 없으면 SUPABASE_POOLER_HOST 가 localhost/127.0.0.1/::1 이 아닐 때 '원격(운영)'이다.
  - 원격인데 ALLOW_PROD_DB_TESTS=1 이 없으면 거부한다. 이 프로젝트의 원격 DB 는 운영 Supabase 하나뿐이다.
  - 접속 정보가 아예 없으면 막을 것이 없다(거부하지 않는다).

파이썬: from prod_guard import refusal, require     bash: python3 scripts/prod_guard.py   (거부하면 종료 코드 2)
표준 라이브러리만 쓴다(비밀값은 읽지도 찍지도 않는다. 호스트 이름만 본다).
"""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from urllib.parse import urlsplit

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
FLAG = "ALLOW_PROD_DB_TESTS"


def _host(url: str) -> str:
    return (urlsplit(url if "://" in url else f"//{url}").hostname or "").lower()


def remote_target(env: Mapping[str, str] | None = None) -> str | None:
    """원격 DB 호스트(운영). 로컬이거나 접속 정보가 없으면 None."""
    e = os.environ if env is None else env
    url = e.get("DATABASE_URL", "")
    if url:
        h = _host(url)
        return None if h in LOCAL_HOSTS else (h or "(알 수 없음)")
    pooler = e.get("SUPABASE_POOLER_HOST", "")
    if pooler and e.get("SUPABASE_DB_PASSWORD"):
        h = _host(pooler)
        return None if h in LOCAL_HOSTS else (h or "(알 수 없음)")
    return None


def refusal(env: Mapping[str, str] | None = None) -> str | None:
    """거부 사유(한국어). 해도 되면 None."""
    e = os.environ if env is None else env
    host = remote_target(e)
    if host is None or e.get(FLAG) == "1":
        return None
    return f"원격(운영) DB({host})에 붙으려 한다. 운영 DB 시험이 맞다면 {FLAG}=1 을 붙인다. 로컬 DB 는 scripts/test_db_local.sh"


def require(env: Mapping[str, str] | None = None) -> None:
    msg = refusal(env)
    if msg:
        raise SystemExit(f"중단: {msg}")


if __name__ == "__main__":
    m = refusal()
    if m:
        print(f"중단: {m}", file=sys.stderr)
        sys.exit(2)
