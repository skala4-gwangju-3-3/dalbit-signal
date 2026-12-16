"""기능 추적표의 'QA-A 시험' 칸을 실제 시험 이름으로 채운다(손으로 적지 않는다).

- qa/api_full/test_*.py: 함수 이름 `test_api15_16_17_...` → API-15·16·17, `test_data01_...` → DATA-01, `test_rt02_...` → RT-02
- qa/e2e_full/*.spec.ts: 시험 제목 맨 앞 `[R-04][DEMO-01..08]` → R-04, DEMO-01..DEMO-08
- 결과 파일(선택): pytest junit xml, Playwright json → 시험마다 통과/실패 표시

사용: python qa/trace_coverage.py --table <기능_추적표.md> [--junit api.xml ...] [--pw e2e.json ...] [--write]
"""
from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

QA = Path(__file__).resolve().parent
PY_RE = re.compile(r"^def (test_((?:api|data|rt)\d\d(?:_\d\d)*)\w*)\(", re.M)
TS_RE = re.compile(r"""\btest(?:\.only)?\(\s*(["'`])((?:\[[A-Z]+-\d\d(?:\.\.\d\d)?\])+)(.*?)\1""")
ID_RE = re.compile(r"\[([A-Z]+)-(\d\d)(?:\.\.(\d\d))?\]")


DOC_RE = re.compile(r'^def (test_\w+)\([^\n]*\)[^\n]*:\n\s+"""((?:\[[A-Z]+-\d\d(?:\.\.\d\d)?\])+)', re.M)


def py_tests() -> dict[str, list[str]]:
    """함수 이름의 api/data/rt 번호 + 독스트링 맨 앞 [R-05][X-08] 같은 화면 기능 ID."""
    out: dict[str, list[str]] = defaultdict(list)
    for f in sorted((QA / "api_full").glob("test_*.py")):
        src = f.read_text(encoding="utf-8")
        for m in PY_RE.finditer(src):
            name, ids = m.group(1), m.group(2)
            pre = re.match(r"[a-z]+", ids).group(0)  # type: ignore[union-attr]
            for n in re.findall(r"\d\d", ids):
                out[f"{pre.upper()}-{n}"].append(f"api_full/{f.name}::{name}")
        for m in DOC_RE.finditer(src):
            for pre, a, b in ID_RE.findall(m.group(2)):
                for n in range(int(a), int(b or a) + 1):
                    out[f"{pre}-{n:02d}"].append(f"api_full/{f.name}::{m.group(1)}")
    return out


def ts_tests() -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for f in sorted((QA / "e2e_full").glob("*.spec.ts")):
        for m in TS_RE.finditer(f.read_text(encoding="utf-8")):
            title = (m.group(2) + m.group(3)).strip()
            for pre, a, b in ID_RE.findall(m.group(2)):
                for n in range(int(a), int(b or a) + 1):
                    out[f"{pre}-{n:02d}"].append(f"e2e_full/{f.name}:{title}")
    return out


def results(junit: list[str], pw: list[str]) -> dict[str, str]:
    """시험 이름 → passed/failed/skipped. 한 파일 안에서는 하나라도 failed 면 failed(두 화면 폭),
    파일끼리는 뒤에 준 파일이 앞 파일을 덮는다(시험을 고친 뒤 다시 돌린 결과를 뒤에 준다)."""
    st: dict[str, str] = {}

    def merge(one: dict[str, str]) -> None:
        st.update(one)

    for x in junit:
        one: dict[str, str] = {}
        for tc in ET.parse(x).getroot().iter("testcase"):
            k = tc.get("name", "")
            v = "failed" if tc.find("failure") is not None or tc.find("error") is not None else "skipped" if tc.find("skipped") is not None else "passed"
            if one.get(k) != "failed":
                one[k] = v
        merge(one)

    def walk(s: dict, one: dict[str, str]) -> None:  # type: ignore[type-arg]
        for spec in s.get("specs", []):
            for t in spec.get("tests", []):
                rs = t.get("results", [])
                v = (rs[-1].get("status") if rs else "skipped") or "skipped"
                v = {"timedOut": "failed", "interrupted": "failed"}.get(v, v)
                k = spec["title"]
                if one.get(k) == "failed" or (one.get(k) == "passed" and v == "skipped"):
                    continue
                one[k] = v
        for c in s.get("suites", []):
            walk(c, one)

    for x in pw:
        one = {}
        for s in json.loads(Path(x).read_text(encoding="utf-8")).get("suites", []):
            walk(s, one)
        merge(one)
    return st


REASONS: dict[str, str] = json.loads((QA / "trace_reasons.json").read_text(encoding="utf-8")) if (QA / "trace_reasons.json").exists() else {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True)
    ap.add_argument("--junit", nargs="*", default=[])
    ap.add_argument("--pw", nargs="*", default=[])
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    cov: dict[str, list[str]] = defaultdict(list)
    for d in (py_tests(), ts_tests()):
        for k, v in d.items():
            cov[k] += v
    st = results(a.junit, a.pw)
    path = Path(a.table)
    lines = path.read_text(encoding="utf-8").splitlines()
    ids_in_table: list[str] = []
    missing: list[str] = []
    for i, ln in enumerate(lines):
        m = re.match(r"^\|\s*([A-Z]+-\d\d)\s*\|", ln)
        if not m:
            continue
        fid = m.group(1)
        ids_in_table.append(fid)
        tests = cov.get(fid, [])
        if tests:
            cells = []
            for t in dict.fromkeys(tests):
                key = t.split("::")[-1] if "::" in t else t.split(":", 1)[1]
                mark = {"passed": "✅", "failed": "❌", "skipped": "⏭"}.get(st.get(key, ""), "·")
                show = t if len(t) <= 110 else t[:108] + "…"
                cells.append(f"{mark} `{show}`")
            cell = "<br>".join(cells)
        else:
            cell = "없음 — " + REASONS[fid] if fid in REASONS else "없음"
            missing.append(fid)
        parts = ln.rstrip().rstrip("|").split("|")
        parts[-1] = f" {cell} "
        lines[i] = "|".join(parts) + "|"
    if a.write:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    extra = sorted(set(cov) - set(ids_in_table))
    print(f"표의 기능 {len(ids_in_table)}개, 시험 연결 {len(ids_in_table) - len(missing)}개, 빠짐 {len(missing)}개")
    print("빠진 기능:", ", ".join(missing) or "없음")
    print("이유 없이 빠진 기능:", ", ".join(m for m in missing if m not in REASONS) or "없음")
    if extra:
        print("표에 없는 ID를 쓴 시험:", ", ".join(extra))


if __name__ == "__main__":
    main()
