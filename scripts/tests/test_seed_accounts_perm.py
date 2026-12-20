"""L26: 직원 비밀번호 파일은 처음부터 0600 으로, 이미 있는 링크·파일을 따라가지 않고 만든다."""
from __future__ import annotations

import os
import stat

from conftest import ROOT


def _mod():
    import importlib.util

    spec = importlib.util.spec_from_file_location("seed_accounts", ROOT / "scripts" / "seed_accounts.py")
    m = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(m)  # type: ignore[union-attr]
    return m


def test_file_created_0600(tmp_path):
    m = _mod()
    old = os.umask(0)  # umask 가 느슨해도 0600 이어야 한다
    try:
        p = tmp_path / "demo_accounts.env"
        m.write_secret_file(p, "A=1\n")
    finally:
        os.umask(old)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and p.read_text() == "A=1\n"
    m.write_secret_file(p, "A=2\n")  # 재실행(덮어쓰기)도 0600
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and p.read_text() == "A=2\n"


def test_symlink_target_not_followed(tmp_path):
    m = _mod()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    p = tmp_path / "demo_accounts.env"
    p.symlink_to(victim)
    m.write_secret_file(p, "A=1\n")
    assert victim.read_text() == "keep"  # 링크 대상이 덮이지 않는다
    assert not p.is_symlink() and p.read_text() == "A=1\n"


def test_inactive_profile_not_reactivated():
    m = _mod()
    assert "active = true" not in m.profile_upsert_sql(reactivate=False)
    assert "active = true" in m.profile_upsert_sql(reactivate=True)


def test_demo_accounts_env_is_gitignored():
    import subprocess

    for path in ("demo_accounts.env", "x/demo_accounts.env"):
        assert subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT).returncode == 0


# ---- C-16: --rotate 중간 실패·부작용 ----------------------------------------------
class _FakeHttp:
    """Supabase Auth 흉내: 계정 8개가 이미 있다. 비밀번호 변경(PUT)은 fail_at 번째에서 500."""

    def __init__(self, m, fail_at: int | None = None):
        self.m, self.fail_at, self.puts = m, fail_at, 0

    def __call__(self, *a, **k):
        return self

    list_status = 200
    only: tuple[str, ...] | None = None  # 지정하면 Auth 에 이 계정만 있다(없는 계정 흉내)

    def get(self, url, **k):
        class R:
            status_code = self.list_status

            def json(s):
                if self.list_status != 200:
                    return {"msg": "invalid api key"}
                return {"users": [{"id": f"id-{key}", "email": f"{key}@{self.m.DOMAIN}"} for key, *_ in self.m.ACCOUNTS if self.only is None or key in self.only]}

        return R()

    def put(self, url, **k):
        self.puts += 1

        class R:
            status_code = 500 if self.puts == self.fail_at else 200

        return R()

    post = put


class _FakeConn:
    def __init__(self):
        self.sql: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, q, params=None):
        self.sql.append(" ".join(q.split()))

        class C:
            rowcount = 1

            def __iter__(s):
                return iter([("S1",), ("S2",), ("S3",)])

        return C()

    def commit(self):
        pass


def _setup(tmp_path, monkeypatch, http):
    m = _mod()
    (tmp_path / ".env").write_text("SUPABASE_URL=http://127.0.0.1:1\nSUPABASE_SERVICE_ROLE_KEY=k\nSUPABASE_PROJECT_REF=r\nSUPABASE_DB_PASSWORD=p\nSUPABASE_POOLER_HOST=h\n")
    monkeypatch.setattr(m, "SECRETS_ENV", tmp_path / ".env")
    monkeypatch.setattr(m, "SECRETS", tmp_path)
    conn = _FakeConn()
    monkeypatch.setattr(m.httpx, "Client", http)
    monkeypatch.setattr(m.psycopg, "connect", lambda *a, **k: conn)
    return m, conn


def test_rotate_failure_keeps_new_passwords_of_already_changed_accounts(tmp_path, monkeypatch):
    """3번째 계정에서 실패해도 앞 두 계정의 새 비밀번호가 파일에 남아 있다(예전: 맨 끝에서 한 번만 써서 사라졌다)."""
    monkeypatch.setattr("sys.argv", ["seed_accounts.py", "--rotate"])
    m, _ = _setup(tmp_path, monkeypatch, _FakeHttp(_mod(), fail_at=3))
    m.httpx.Client = _FakeHttp(m, fail_at=3)
    assert m.main() == 1
    saved = dict(x.split("=", 1) for x in (tmp_path / "demo_accounts.env").read_text().splitlines())
    first = [k for k, *_ in m.ACCOUNTS][:2]
    for key in first:
        assert saved.get(f"DEMO_PASSWORD_{key}"), f"{key} 새 비밀번호가 파일에 없다"
    assert stat.S_IMODE((tmp_path / "demo_accounts.env").stat().st_mode) == 0o600


def test_passwords_only_does_not_touch_profiles_roster_or_changes(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["seed_accounts.py", "--passwords-only"])
    m, conn = _setup(tmp_path, monkeypatch, None)
    http = _FakeHttp(m)
    m.httpx.Client = http
    assert m.main() == 0
    assert http.puts == len(m.ACCOUNTS)  # 계정마다 비밀번호만 바꾼다
    assert conn.sql == [], f"--passwords-only 가 DB 를 건드렸다: {conn.sql[:3]}"
    saved = dict(x.split("=", 1) for x in (tmp_path / "demo_accounts.env").read_text().splitlines())
    assert all(saved.get(f"DEMO_PASSWORD_{k}") for k, *_ in m.ACCOUNTS)


def test_passwords_only_fails_when_user_list_is_not_200(tmp_path, monkeypatch, capsys):
    """R3R-08: 서비스 키가 틀려 목록이 401 이면 8계정이 '건너뜀'으로 끝나지 않고 비-0 으로 끝난다."""
    monkeypatch.setattr("sys.argv", ["seed_accounts.py", "--passwords-only"])
    m, conn = _setup(tmp_path, monkeypatch, None)
    http = _FakeHttp(m)
    http.list_status = 401
    m.httpx.Client = http
    assert m.main() != 0
    assert http.puts == 0
    assert not (tmp_path / "demo_accounts.env").exists()


def test_passwords_only_fails_when_no_account_was_changed(tmp_path, monkeypatch):
    """R3R-08: 목록은 200 인데 우리 계정이 하나도 없어 0건 교체면 비-0."""
    monkeypatch.setattr("sys.argv", ["seed_accounts.py", "--passwords-only"])
    m, conn = _setup(tmp_path, monkeypatch, None)
    http = _FakeHttp(m)
    http.only = ()
    m.httpx.Client = http
    assert m.main() != 0
    assert http.puts == 0


def test_rotate_rerun_adds_no_roster_changes_row_when_nothing_was_added():
    """roster_changes 는 실제로 근무 칸이 늘었을 때만 한 줄 남긴다(예전: 실행할 때마다 상권마다 한 줄)."""
    m = _mod()
    conn = _FakeConn()

    class NoRow(_FakeConn):
        def execute(self, q, params=None):
            self.sql.append(" ".join(q.split()))

            class C:
                rowcount = 0

            return C()

    conn = NoRow()
    n = m.seed_roster(conn, {k: f"id-{k}" for k, *_ in m.ACCOUNTS})
    assert n == 0
    assert not any("roster_changes" in s for s in conn.sql)


# ---- C-16: vercel_env_sync.sh 는 add·update 가 실패해도 기존 값을 지우지 않는다 ------------------
def test_env_sync_keeps_old_value_when_add_and_update_fail(tmp_path):
    import subprocess

    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "vercel.log"
    (bindir / "vercel").write_text('#!/bin/bash\necho "$*" >> "$FAKE_LOG"\ncat >/dev/null\ncase "$1 $2" in "env add"|"env update") exit 1;; esac\nexit 0\n')
    (bindir / "vercel").chmod(0o755)
    sec = tmp_path / "s"
    sec.mkdir()
    (sec / ".env").write_text("MY_NAME=value1\n")
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_LOG": str(log), "DALBIT_SECRETS": str(sec / ".env"), "HOME": str(tmp_path)}
    p = subprocess.run(["bash", str(ROOT / "scripts" / "vercel_env_sync.sh"), "MY_NAME"], capture_output=True, text=True, env=env, cwd=ROOT, timeout=30)
    assert p.returncode != 0
    calls = log.read_text()
    assert "env rm" not in calls, f"add 가 실패했는데 기존 값을 지웠다:\n{calls}"


def test_env_sync_updates_existing_value_in_place(tmp_path):
    """이미 있는 변수: add 는 실패하고 update 가 값을 바꾼다. 지우지(rm) 않는다."""
    import subprocess

    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "vercel.log"
    (bindir / "vercel").write_text(
        '#!/bin/bash\necho "$*" >> "$FAKE_LOG"\ncat >/dev/null\nif [ "$1 $2" = "env add" ]; then exit 1; fi\nexit 0\n'
    )
    (bindir / "vercel").chmod(0o755)
    sec = tmp_path / "s"
    sec.mkdir()
    (sec / ".env").write_text("MY_NAME=value1\n")
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_LOG": str(log), "DALBIT_SECRETS": str(sec / ".env"), "HOME": str(tmp_path)}
    p = subprocess.run(["bash", str(ROOT / "scripts" / "vercel_env_sync.sh"), "MY_NAME"], capture_output=True, text=True, env=env, cwd=ROOT, timeout=30)
    assert p.returncode == 0, p.stdout + p.stderr
    calls = log.read_text()
    assert "env update MY_NAME production" in calls and "env rm" not in calls
    assert "바꿈: MY_NAME" in p.stdout
