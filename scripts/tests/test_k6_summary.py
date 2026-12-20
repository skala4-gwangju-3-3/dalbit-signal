"""M11: k6 요약 파일에 세션 쿠키가 남지 않는다. 결과 파일은 추적되지 않고, gitleaks 규칙이 쿠키 모양을 잡는다."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from conftest import ROOT

# 시험용 가짜 값(실제 쿠키 아님). Fernet 토큰 모양: gAAAA + 긴 url-safe base64
FAKE = "gAAAAAB" + "xYz0123456789_-" * 6 + "=="
RUN = """
import(process.argv[1]).then((m) => {
  const data = JSON.parse(process.argv[2]);
  process.stdout.write(JSON.stringify(m.sanitizeSummary(data)));
});
"""


def _run(data: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    r = subprocess.run([node, "-e", RUN, "file://" + str(ROOT / "loadtest" / "summary_scrub.mjs"), json.dumps(data)], capture_output=True, text=True, check=True)
    return r.stdout


def test_k6_summary_has_no_session_value():
    data = {
        "metrics": {"http_req_duration": {"values": {"p(95)": 123.4, "avg": 50}}, "checks": {"values": {"rate": 1}}},
        "setup_data": {"sessions": {"ops": FAKE, "duty": FAKE}, "started": 1},
        "root_group": {"checks": [{"name": f"cookie dalbit_session={FAKE}"}]},
        "state": {"testRunDurationMs": 1000},
    }
    out = _run(data)
    assert FAKE not in out and "gAAAA" not in out and "sessions" not in out and "dalbit_session=g" not in out
    got = json.loads(out)
    assert got["metrics"]["http_req_duration"]["values"]["p(95)"] == 123.4  # 지표는 그대로


def test_k6_script_wires_sanitizer_and_run_script_has_no_raw_export():
    js = (ROOT / "loadtest" / "k6_load.js").read_text(encoding="utf-8")
    assert "handleSummary" in js and "sanitizeSummary" in js
    sh = (ROOT / "loadtest" / "run_k6.sh").read_text(encoding="utf-8")
    code = "\n".join(ln for ln in sh.splitlines() if not ln.lstrip().startswith("#"))
    assert "--summary-export" not in code and "SUMMARY_OUT" in code


def test_results_are_ignored_by_git():
    paths = [
        "loadtest/results/2026-12-16/tuning/k6_x_summary.json",
        "loadtest/results/2026-12-16/tuning/k6_x_out.txt",
        "loadtest/results/2026-12-16/tuning/k6_x_uvicorn.log",
        "loadtest/results/2026-12-16/tuning/k6_x_db.txt",
    ]
    r = subprocess.run(["git", "check-ignore", *paths], cwd=ROOT, capture_output=True, text=True)
    assert sorted(r.stdout.split()) == sorted(paths)


@pytest.mark.skipif(not shutil.which("gitleaks"), reason="gitleaks 없음")
def test_gitleaks_rule_catches_session_cookie(tmp_path):
    (tmp_path / "a.txt").write_text(f'Set-Cookie: dalbit_session={FAKE}; HttpOnly\n', encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({"sessions": {"ops": FAKE}}), encoding="utf-8")
    (tmp_path / "ok.txt").write_text("dalbit_session 쿠키는 HttpOnly 로 보낸다. gAAAA 로 시작하는 토큰은 여기 없다\n", encoding="utf-8")
    r = subprocess.run(["gitleaks", "detect", "--no-git", "--source", str(tmp_path), "--config", str(ROOT / ".gitleaks.toml"), "--redact", "--no-banner", "--report-format", "json", "--report-path", str(tmp_path / "r.json")],
                       capture_output=True, text=True)
    found = {Path_(f["File"]).name for f in json.loads((tmp_path / "r.json").read_text())}
    assert {"a.txt", "b.json"} <= found and "ok.txt" not in found, r.stdout + r.stderr


def Path_(s: str):  # noqa: N802
    from pathlib import Path

    return Path(s)


def test_scan_secrets_script(tmp_path):
    (tmp_path / "k6_summary.json").write_text(json.dumps({"sessions": {"ops": FAKE}}), encoding="utf-8")
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "k6_summary.json").write_text(json.dumps({"metrics": {"a": 1}}), encoding="utf-8")
    script = ROOT / "scripts" / "scan_secrets_in_results.sh"
    bad = subprocess.run(["bash", str(script), str(tmp_path)], capture_output=True, text=True)
    assert bad.returncode == 1 and FAKE not in bad.stdout + bad.stderr  # 값은 찍지 않는다
    assert subprocess.run(["bash", str(script), str(clean)], capture_output=True).returncode == 0
