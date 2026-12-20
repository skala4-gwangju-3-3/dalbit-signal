"""C-03: 12/20 새 기기 한도(newdev·newdevc, 같은 IP 10분 20대) 뒤에도 QA·부하·보안 점검 도구가 '다시 돌리기'로 돈다.
운영 한도는 그대로 두고 도구만 바꾼다: 로컬 서버(TRUST_PROXY_HEADERS=1)에는 요청마다 다른 X-Real-IP 를 보내고, 운영에는 보내지 않는다."""
from __future__ import annotations

import re
import subprocess
import sys

from conftest import ROOT, clean_env

QA = ROOT / "qa"


def _py(code: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, '{QA / 'api_full'}'); {code}"],
        capture_output=True, text=True, env=clean_env(DALBIT_SECRETS="/nonexistent/.env", **env), cwd=ROOT / "api", timeout=60,
    )


def test_api_full_new_report_uses_fresh_ip_only_on_local_base():
    code = "import conftest as c; a = c.Api(fresh_ip=True); print(a.c.headers.get('x-real-ip', '-'))"
    local = _py(code, BASE_URL="http://127.0.0.1:8000")
    assert local.returncode == 0, local.stderr[-400:]
    assert re.fullmatch(r"10\.\d+\.\d+\.\d+", local.stdout.strip()), local.stdout
    prod = _py(code, BASE_URL="https://dalbit-signal.vercel.app")
    assert prod.returncode == 0, prod.stderr[-400:]
    assert prod.stdout.strip() == "-", "운영 주소에는 위조 IP 헤더를 보내지 않는다"
    plain = _py("import conftest as c; print(c.Api().c.headers.get('x-real-ip', '-'))", BASE_URL="http://127.0.0.1:8000")
    assert plain.stdout.strip() == "-", "기본 Api()는 IP 를 바꾸지 않는다(IP 한도를 직접 시험하는 시험이 있다)"


def test_api_full_dsn_accepts_a_local_database():
    p = _py("import conftest as c; print(c.dsn())", DATABASE_URL="postgresql://postgres:pw@127.0.0.1:54399/postgres")
    assert p.returncode == 0, p.stderr[-400:]
    assert p.stdout.strip().endswith("@127.0.0.1:54399/postgres")


def test_k6_gives_every_vu_its_own_ip_and_run_k6_enables_proxy_headers_only_for_local_uvicorn():
    js = (ROOT / "loadtest" / "k6_load.js").read_text(encoding="utf-8")
    assert re.search(r'"X-Real-IP"', js) and "X-Forwarded-For" not in js, "k6 는 서버가 읽는 X-Real-IP 로 VU 마다 다른 IP 를 보낸다"
    sh = (ROOT / "loadtest" / "run_k6.sh").read_text(encoding="utf-8")
    uv = next(ln for ln in sh.splitlines() if "uvicorn app.main:app" in ln)
    assert "TRUST_PROXY_HEADERS=1" in sh and "127.0.0.1" in uv, "로컬 uvicorn(127.0.0.1)에만 전달 헤더를 믿게 한다"


def test_run_k6_exits_with_the_k6_exit_code():
    sh = (ROOT / "loadtest" / "run_k6.sh").read_text(encoding="utf-8")
    assert re.search(r'^exit "\$RC"\s*$', sh, flags=re.M), "k6 가 임계값을 못 넘겨도 항상 0 으로 끝났다"


def test_sec_check_login_limit_reads_the_real_constant():
    src = (QA / "security" / "sec_check.py").read_text(encoding="utf-8")
    m = re.search(r"^LOGIN_IP_LIMIT = (\d+)", (ROOT / "api/app/routers/auth_me.py").read_text(encoding="utf-8"), flags=re.M)
    assert m, "api 에 LOGIN_IP_LIMIT 상수가 있다"
    block = src[src.index("# ---- 3-11"):]
    assert "LOGIN_IP_LIMIT" in block and "range(5)" not in block, "3-11 은 실제 IP 한도 상수를 읽어 한도+1번째를 본다(예전: 5회 뒤 6번째 = 이메일을 바꾸면 401)"
