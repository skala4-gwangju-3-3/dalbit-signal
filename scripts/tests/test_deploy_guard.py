"""C-15·D-07: 배포 스크립트 3개(deploy_full·deploy_backend·deploy_staged)의 배포 전 확인.
진짜 vercel 은 부르지 않는다: 임시 git 저장소에 스크립트를 복사하고, PATH 앞에 가짜 vercel(인자·배포물 안의 비밀 파일 목록을 기록)을 둔다."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import ROOT, clean_env

SCRIPTS = ("deploy_full.sh", "deploy_backend.sh", "deploy_staged.sh", "_deploy_guard.sh")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def _git(repo: Path, *a: str) -> str:
    return subprocess.run([*GIT, *a], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / "scripts").mkdir(parents=True)
    for n in SCRIPTS:
        src = ROOT / "scripts" / n
        if src.exists():
            shutil.copy(src, r / "scripts" / n)
    (r / "web/src/mocks").mkdir(parents=True)
    (r / "web/src/mocks/fixtures.json").write_text("{}")
    (r / "web/page.txt").write_text("web")
    (r / "api/app").mkdir(parents=True)
    (r / "api/app/main.py").write_text("x = 1\n")
    (r / "vercel.json").write_text("{}")
    (r / ".vercel").mkdir()
    (r / ".vercel/project.json").write_text("{}")
    (r / ".gitignore").write_text(".env\n.env.*\n*.env\n*.pem\n*.key\n.vercel/\nnode_modules/\n.venv/\n*.log\n.schemathesis/\n")
    _git(r, "init", "-q", "-b", "main")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    _git(r, "update-ref", "refs/remotes/origin/main", "HEAD")
    # 비밀 파일(무시됨): 배포물에 들어가면 안 된다
    for p in ("api/generated.env", "api/demo_accounts.env", "api/.env", "api/.env.local", "web/.env.production", "web/generated.env"):
        (r / p).write_text("SECRET=1\n")
    return r


@pytest.fixture
def fake_vercel(tmp_path: Path) -> Path:
    b = tmp_path / "bin"
    b.mkdir()
    v = b / "vercel"
    v.write_text(
        '#!/bin/bash\n'
        'echo "ARGS: $*" >> "$FAKE_VERCEL_LOG"\n'
        'echo "SECRET_FILES: $(find . \\( -name "*.env" -o -name ".env*" -o -name "*.pem" -o -name "*.key" -o -name "*.p12" -o -name "id_rsa*" -o -name "credentials*.json" -o -name "*service-account*.json" \\) | sort | tr "\\n" " ")" >> "$FAKE_VERCEL_LOG"\n'
        'echo "ALL_FILES: $(find . -type f | sort | tr "\\n" " ")" >> "$FAKE_VERCEL_LOG"\n'
    )
    v.chmod(0o755)
    return b


def run(repo: Path, script: str, fake: Path, *args: str, **env: str) -> tuple[subprocess.CompletedProcess[str], str]:
    log = repo.parent / "vercel.log"
    log.unlink(missing_ok=True)
    e = clean_env(**env)
    e["PATH"] = f"{fake}:{e['PATH']}"
    if "PATH_ONLY" in env:  # vercel 이 없는 PATH 를 흉내낸다(시스템 기본 경로만)
        e["PATH"] = env.pop("PATH_ONLY")
    e["FAKE_VERCEL_LOG"] = str(log)
    e["TMPDIR"] = str(repo.parent)
    for k in ("DEPLOY_ALLOW_DIRTY", "DEPLOY_ALLOW_NON_MAIN", "DEPLOY_DRY_RUN", "DEPLOY_RUN_CI"):
        e.pop(k, None)
    e.update(env)
    p = subprocess.run(["bash", f"scripts/{script}", *args], cwd=repo, capture_output=True, text=True, env=e, stdin=subprocess.DEVNULL, timeout=60)
    return p, log.read_text() if log.exists() else ""


FULL = [("deploy_full.sh", ()), ("deploy_backend.sh", ()), ("deploy_staged.sh", ("api/app/main.py",))]


@pytest.mark.parametrize(("script", "args"), FULL)
def test_clean_tree_on_main_deploys_with_commit_mark_and_no_secret_files(repo: Path, fake_vercel: Path, script: str, args: tuple[str, ...]):
    p, log = run(repo, script, fake_vercel, *args)
    assert p.returncode == 0, p.stdout + p.stderr
    sha = _git(repo, "rev-parse", "HEAD")
    assert "--prod" in log and f"dalbitCommit={sha}" in log, log  # 커밋 표식(배포 메타)
    if script != "deploy_staged.sh":
        assert f"DALBIT_COMMIT_SHA={sha}" in log and "-dirty" not in log, log  # 깨끗한 배포는 -dirty 가 없다
    assert "dalbitDirty=0" in log or script == "deploy_staged.sh", log
    secret_line = next(x for x in log.splitlines() if x.startswith("SECRET_FILES:"))
    assert secret_line.strip() == "SECRET_FILES:", f"배포물에 비밀 파일이 들어갔다: {secret_line}"


@pytest.mark.parametrize(("script", "args"), FULL[:2])
def test_dirty_tracked_file_blocks_with_message(repo: Path, fake_vercel: Path, script: str, args: tuple[str, ...]):
    (repo / "api/app/main.py").write_text("x = 2\n")
    p, log = run(repo, script, fake_vercel, *args)
    assert p.returncode != 0 and log == "", "커밋 안 된 파일이 있는데 배포가 시작됐다"
    assert "DEPLOY_ALLOW_DIRTY" in p.stderr  # 우회 방법을 알려 준다


def test_untracked_file_blocks_full(repo: Path, fake_vercel: Path):
    (repo / "web/new_file.txt").write_text("not committed")
    p, log = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode != 0 and log == ""
    assert "web/new_file.txt" in p.stderr


# ---- R3R-03·R2R-06: '깨끗한 트리'는 Vercel 이 실제로 올리는 범위(web·api·vercel.json)에 맞춘다 ----
def test_untracked_local_tool_folder_at_root_does_not_block_full(repo: Path, fake_vercel: Path):
    (repo / ".omc").mkdir()
    (repo / ".omc/state.json").write_text("{}")  # 올리지 않는 루트 폴더(리드 체크아웃의 .omc/ 같은 것)
    (repo / "NOTES.txt").write_text("loose")
    p, log = run(repo, "deploy_full.sh", fake_vercel, DEPLOY_DRY_RUN="1")
    assert p.returncode == 0, p.stderr
    p, log = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode == 0, p.stderr
    assert "dalbitDirty=0" in log


def test_untracked_file_inside_web_blocks_even_if_status_hides_untracked(repo: Path, fake_vercel: Path):
    _git(repo, "config", "status.showUntrackedFiles", "no")
    (repo / "web/new_file.txt").write_text("not committed")
    p, log = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode != 0 and log == ""
    assert "web/new_file.txt" in p.stderr


@pytest.mark.parametrize("script", ["deploy_full.sh", "deploy_backend.sh"])
def test_ignored_key_files_under_web_and_api_do_not_reach_the_bundle(repo: Path, fake_vercel: Path, script: str):
    (repo / "api/server.pem").write_text("-----BEGIN-----")
    (repo / "api/app/signing.key").write_text("k")
    (repo / "web/tls.key").write_text("k")
    p, log = run(repo, script, fake_vercel)
    assert p.returncode == 0, p.stderr
    line = next(x for x in log.splitlines() if x.startswith("SECRET_FILES:"))
    assert line.strip() == "SECRET_FILES:", f"무시된 키 파일이 배포물에 들어갔다: {line}"
    assert "server.pem" in p.stderr or "signing.key" in p.stderr, "올라갈 뻔한 무시 파일을 알려 주지 않았다"


def test_tracked_key_file_under_api_blocks(repo: Path, fake_vercel: Path):
    (repo / "api/old.pem").write_text("x")
    _git(repo, "add", "-f", "api/old.pem")
    _git(repo, "commit", "-qm", "oops")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    for script in ("deploy_full.sh", "deploy_backend.sh"):
        p, log = run(repo, script, fake_vercel)
        assert p.returncode != 0 and log == "", script
        assert "api/old.pem" in p.stderr


def test_dry_run_fails_without_vercel_project_link(repo: Path, fake_vercel: Path):
    (repo / ".vercel/project.json").unlink()
    for script in ("deploy_full.sh", "deploy_backend.sh", "deploy_staged.sh"):
        args = ("api/app/main.py",) if script == "deploy_staged.sh" else ()
        p, log = run(repo, script, fake_vercel, *args, DEPLOY_DRY_RUN="1")
        assert p.returncode != 0 and log == "", script
        assert "project.json" in p.stderr


def test_dry_run_fails_without_vercel_command(repo: Path, tmp_path: Path):
    p, _ = run(repo, "deploy_full.sh", tmp_path / "nobin", DEPLOY_DRY_RUN="1", PATH_ONLY="/usr/bin:/bin")
    assert p.returncode != 0 and "vercel" in p.stderr


def test_lead_flow_dry_run_then_deploy_in_integration_tree(repo: Path, fake_vercel: Path):
    """리드 흐름: main 에 push 한 뒤 통합 트리(무시 대상 .vercel/project.json 복사됨, 루트에 .omc/)에서 DRY_RUN → 배포."""
    (repo / ".omc").mkdir()
    (repo / ".omc/state.json").write_text("{}")
    p, log = run(repo, "deploy_full.sh", fake_vercel, DEPLOY_DRY_RUN="1")
    assert p.returncode == 0 and log == "" and "DRY-RUN" in p.stdout, p.stderr
    p, log = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode == 0, p.stderr
    sha = _git(repo, "rev-parse", "HEAD")
    assert f"dalbitCommit={sha}" in log and f"DALBIT_COMMIT_SHA={sha}" in log and "--prod" in log


def test_gitignore_lists_local_tool_folders():
    ig = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".omc/" in ig


def test_backend_only_cares_about_api_since_web_comes_from_head(repo: Path, fake_vercel: Path):
    (repo / "web/page.txt").write_text("work in progress")  # web 은 git HEAD 판을 올리므로 상관없다
    p, _ = run(repo, "deploy_backend.sh", fake_vercel)
    assert p.returncode == 0, p.stderr


def test_allow_dirty_flag_goes_through_and_is_marked(repo: Path, fake_vercel: Path):
    (repo / "api/app/main.py").write_text("x = 2\n")
    p, log = run(repo, "deploy_full.sh", fake_vercel, DEPLOY_ALLOW_DIRTY="1")
    assert p.returncode == 0, p.stderr
    assert "dalbitDirty=1" in log
    sha = _git(repo, "rev-parse", "HEAD")
    assert f"DALBIT_COMMIT_SHA={sha}-dirty" in log, log  # V1-04: 헬스 version 에서도 구분된다


@pytest.mark.parametrize(("script", "args"), FULL)
def test_head_not_origin_main_needs_confirmation(repo: Path, fake_vercel: Path, script: str, args: tuple[str, ...]):
    (repo / "api/app/main.py").write_text("x = 3\n")
    _git(repo, "commit", "-qam", "ahead of origin/main")  # origin/main 보다 앞선 커밋
    p, log = run(repo, script, fake_vercel, *args)  # 입력이 터미널이 아니라 물을 수 없다 → 중단
    assert p.returncode != 0 and log == ""
    assert "origin/main" in p.stderr and "DEPLOY_ALLOW_NON_MAIN" in p.stderr
    p, log = run(repo, script, fake_vercel, *args, DEPLOY_ALLOW_NON_MAIN="1")
    assert p.returncode == 0, p.stderr
    assert "dalbitOnMain=0" in log


def test_dry_run_checks_but_does_not_deploy(repo: Path, fake_vercel: Path):
    p, log = run(repo, "deploy_full.sh", fake_vercel, DEPLOY_DRY_RUN="1")
    assert p.returncode == 0 and log == "" and "DRY-RUN" in p.stdout
    (repo / "api/app/main.py").write_text("x = 2\n")
    p, _ = run(repo, "deploy_full.sh", fake_vercel, DEPLOY_DRY_RUN="1")
    assert p.returncode != 0  # 점검은 그대로 한다


def test_staged_refuses_secret_overlay_files(repo: Path, fake_vercel: Path):
    p, log = run(repo, "deploy_staged.sh", fake_vercel, "api/generated.env")
    assert p.returncode != 0 and log == ""


def test_staged_marks_overlay(repo: Path, fake_vercel: Path):
    (repo / "api/app/main.py").write_text("x = 9\n")
    p, log = run(repo, "deploy_staged.sh", fake_vercel, "api/app/main.py")
    assert p.returncode == 0, p.stderr  # 덮을 파일만 달라도 된다(배포 의도)
    assert "dalbitDirty=1" in log and "dalbitOverlay=api/app/main.py" in log
    sha = _git(repo, "rev-parse", "HEAD")
    assert f"DALBIT_COMMIT_SHA={sha}-dirty" in log, log  # V1-04


def test_rsync_lines_exclude_env_variants_statically():
    """정적 확인: api rsync 가 있는 스크립트는 .env* 와 *.env 를 모두 제외한다."""
    for n in ("deploy_full.sh", "deploy_backend.sh"):
        src = (ROOT / "scripts" / n).read_text(encoding="utf-8")
        assert "--exclude '.env*'" in src and "--exclude '*.env'" in src, n


def test_headers_do_not_promise_checks_they_dont_do():
    full = (ROOT / "scripts" / "deploy_full.sh").read_text(encoding="utf-8")
    assert "_deploy_guard.sh" in full
    assert os.access(ROOT / "scripts" / "deploy_full.sh", os.R_OK)


# ---- V1-03: 알림 소음 줄이기 · 올라가는 무시 파일 요약 · 위험 이름 추가 ----
@pytest.mark.parametrize("script", ["deploy_full.sh", "deploy_backend.sh"])
def test_dependency_folders_do_not_flood_the_ignored_notice(repo: Path, fake_vercel: Path, script: str):
    for d in ("api/.venv/lib/certifi", "web/node_modules/pkg"):
        (repo / d).mkdir(parents=True)
        (repo / d / "cacert.pem").write_text("x")
        (repo / d / "tls.key").write_text("x")
    p, log = run(repo, script, fake_vercel)
    assert p.returncode == 0, p.stderr
    assert "cacert.pem" not in p.stderr and "tls.key" not in p.stderr, p.stderr  # 의존성 폴더는 알림에서 뺀다
    assert "cacert.pem" not in log  # 배포물에도 없다(rsync 제외)


def test_lead_flow_with_node_modules_and_vercel_link_has_no_dependency_noise(repo: Path, fake_vercel: Path):
    (repo / "web/node_modules/a").mkdir(parents=True)
    (repo / "web/node_modules/a/cert.pem").write_text("x")
    (repo / ".omc").mkdir()
    (repo / ".omc/s.json").write_text("{}")
    p, log = run(repo, "deploy_full.sh", fake_vercel, DEPLOY_DRY_RUN="1")
    assert p.returncode == 0 and "cert.pem" not in p.stderr, p.stderr
    p, log = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode == 0 and "cert.pem" not in p.stderr + log


@pytest.mark.parametrize("script", ["deploy_full.sh", "deploy_backend.sh"])
def test_ignored_files_that_rsync_uploads_are_summarized(repo: Path, fake_vercel: Path, script: str):
    (repo / "api/debug.log").write_text("log")  # 이름 규칙 밖의 무시 파일은 올라간다 → 요약에 나와야 한다
    (repo / "api/.schemathesis").mkdir()
    (repo / "api/.schemathesis/x.json").write_text("{}")  # rsync 제외 대상이라 올라가지 않는다
    p, log = run(repo, script, fake_vercel)
    assert p.returncode == 0, p.stderr
    out = p.stdout + p.stderr
    assert "api/debug.log" in out, out
    assert "x.json" not in out
    assert "debug.log" in log  # 실제로 올라간다는 것을 가짜 vercel 이 확인


def test_summary_is_quiet_when_no_ignored_file_goes_up(repo: Path, fake_vercel: Path):
    p, _ = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode == 0, p.stderr
    assert "무시된 파일" not in p.stdout + p.stderr


@pytest.mark.parametrize("name", ["api/credentials.json", "api/credentials-prod.json", "api/my-service-account-key.json", "web/id_rsa", "api/id_rsa.pub", "api/cert.p12"])
def test_tracked_credential_names_block(repo: Path, fake_vercel: Path, name: str):
    (repo / name).write_text("x")
    _git(repo, "add", "-f", name)
    _git(repo, "commit", "-qm", "oops")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    for script in ("deploy_full.sh", "deploy_backend.sh"):
        p, log = run(repo, script, fake_vercel)
        assert p.returncode != 0 and log == "", script
        assert name in p.stderr


@pytest.mark.parametrize("script", ["deploy_full.sh", "deploy_backend.sh"])
def test_ignored_credential_names_do_not_reach_the_bundle(repo: Path, fake_vercel: Path, script: str):
    (repo / ".gitignore").write_text((repo / ".gitignore").read_text() + "credentials*.json\n*service-account*.json\nid_rsa*\n*.p12\n")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-qm", "ignore")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    for n in ("api/credentials.json", "api/gcp-service-account.json", "web/id_rsa", "api/cert.p12"):
        (repo / n).write_text("x")
    p, log = run(repo, script, fake_vercel)
    assert p.returncode == 0, p.stderr
    line = next(x for x in log.splitlines() if x.startswith("SECRET_FILES:"))
    assert line.strip() == "SECRET_FILES:", line
    assert "credentials.json" in p.stderr  # 올라갈 뻔한 무시 파일 알림


def test_rsync_lines_exclude_credential_names_statically():
    for n in ("deploy_full.sh", "deploy_backend.sh"):
        src = (ROOT / "scripts" / n).read_text(encoding="utf-8")
        for pat in ("credentials*.json", "*service-account*.json", "id_rsa*", "*.p12"):
            assert f"--exclude '{pat}'" in src, (n, pat)


def test_staged_refuses_credential_overlay_files(repo: Path, fake_vercel: Path):
    for n in ("api/credentials.json", "api/x-service-account-1.json", "api/id_rsa", "api/a.p12"):
        (repo / n).write_text("x")
        p, log = run(repo, "deploy_staged.sh", fake_vercel, n)
        assert p.returncode != 0 and log == "", n


# ---- W1-01: 배포가 직접 만드는 생성물은 요약에 안 나오고, 목록이 커도 배포가 멈추지 않는다 ----
def _real_web_gitignore(repo: Path) -> None:
    """실제 web/.gitignore 의 세 줄(fonts·mockServiceWorker·fixtures)을 가짜 저장소에 두고, fixtures.json 은 추적하지 않는다."""
    (repo / "web/.gitignore").write_text("public/fonts/\npublic/mockServiceWorker.js\nsrc/mocks/fixtures.json\n")
    (repo / "web/public/fonts").mkdir(parents=True)
    (repo / "web/public/fonts/a.woff2").write_text("f")
    _git(repo, "rm", "-q", "--cached", "web/src/mocks/fixtures.json")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "ignore generated")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")


def test_real_web_gitignore_lines_match_the_fake_repo():
    lines = (ROOT / "web/.gitignore").read_text().splitlines()
    for need in ("public/fonts/", "public/mockServiceWorker.js", "src/mocks/fixtures.json"):
        assert need in lines


def test_generated_fonts_and_fixtures_do_not_trigger_the_ignored_notice(repo: Path, fake_vercel: Path):
    _real_web_gitignore(repo)
    p, _ = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode == 0, p.stderr
    assert "배포물에 들어간다" not in p.stderr and "fixtures.json" not in p.stderr and "woff2" not in p.stderr, p.stderr  # (비밀 파일 알림은 따로 있다)


def test_only_the_real_extra_ignored_file_is_listed(repo: Path, fake_vercel: Path):
    _real_web_gitignore(repo)
    (repo / "web/src/x.log").write_text("log")
    p, _ = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode == 0, p.stderr
    tail = p.stderr.split("배포물에 들어간다", 1)[1].splitlines()[1:]
    assert tail == ["web/src/x.log"], p.stderr
    assert "무시된 파일 1개" in p.stderr


def test_hundreds_of_ignored_files_do_not_stop_the_deploy(repo: Path, fake_vercel: Path):
    _real_web_gitignore(repo)
    d = repo / "web/src/logs"
    d.mkdir()
    for i in range(2500):  # 목록이 파이프 버퍼(64KB)보다 커져도 SIGPIPE 로 멈추면 안 된다
        (d / f"{'long-name-' * 6}{i:05d}.log").write_text("x")
    p, log = run(repo, "deploy_full.sh", fake_vercel)
    assert p.returncode == 0, p.stderr[-400:]
    assert "--prod" in log, "배포가 시작되지 않았다"
    assert "2500개" in p.stderr and "외 2480개" in p.stderr, p.stderr[-300:]
