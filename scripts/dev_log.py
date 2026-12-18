#!/usr/bin/env python3
"""사전 개발 기록 자동 갱신 (SPEC M15·4-8, 공지 260 대응).

docs/사전개발_기록.md 의 <!-- AUTO:START --> ~ <!-- AUTO:END --> 사이만 다시 쓴다(위쪽 손글씨 부분은 건드리지 않는다).
  (가) 수집 원자료 표: 자료 종류 × 장소별 첫·마지막 수집 시각, 줄 수, 서울시 자료 기준 시각 범위
       - 원자료는 읽기 전용으로 연다. 저장소에 복사하지 않는다(생활인구 재배포 금지).
  (나) git 이력 표: 날짜·제목·바뀐 파일 수 (저장소가 git 이면)
  (다) 갱신 시각과 명령
표준 라이브러리만 쓴다. 비밀값을 읽지 않는다.

사용: python3 scripts/dev_log.py [--src <수집 폴더>] [--check]
  --check: 파일을 쓰지 않고, 지금 내용과 다르면 종료 코드 1 (CI·운전 스크립트용)
나중에(B-33): --db 로 app.v_data_coverage(DB 적재분)도 같은 표에 붙인다.
"""
import argparse
import collections
import datetime as dt
import gzip
import json
import os
import pathlib
import subprocess
import sys

APP = pathlib.Path(__file__).resolve().parents[1]
R = APP.parent
DOC = APP / "docs" / "사전개발_기록.md"
DEFAULT_SRC = pathlib.Path(os.environ.get("DALBIT_DATA_DIR") or R / "본선준비" / "데이터" / "수집")  # 수집 원자료(저장소 밖)
KST = dt.timezone(dt.timedelta(hours=9))
START, END = "<!-- AUTO:START -->", "<!-- AUTO:END -->"


def open_lines(p: pathlib.Path):
    op = gzip.open if p.suffix == ".gz" else open
    with op(p, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                yield line


def data_time(kind: str, body) -> str | None:
    try:
        if kind == "ppltn":
            return body["SeoulRtd.citydata_ppltn"][0]["PPLTN_TIME"]
        if kind == "citydata":
            return body["CITYDATA"]["LIVE_PPLTN_STTS"][0]["PPLTN_TIME"]
    except (KeyError, IndexError, TypeError):
        return None
    return None


def scan(src: pathlib.Path):
    stats = collections.defaultdict(lambda: {"n": 0, "bad": 0, "first": None, "last": None, "dt_min": None, "dt_max": None})
    for kind_dir in sorted(p for p in src.iterdir() if p.is_dir()):
        for f in sorted(kind_dir.glob("*.jsonl*")):
            for line in open_lines(f):
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    stats[(kind_dir.name, "?")]["bad"] += 1
                    continue
                s = stats[(kind_dir.name, rec.get("place", "?"))]
                s["n"] += 1
                fa = rec.get("fetched_at")
                if fa:
                    s["first"] = min(filter(None, [s["first"], fa]))
                    s["last"] = max(filter(None, [s["last"], fa]))
                d = data_time(kind_dir.name, rec.get("body"))
                if d:
                    s["dt_min"] = min(filter(None, [s["dt_min"], d]))
                    s["dt_max"] = max(filter(None, [s["dt_max"], d]))
                else:
                    s["bad"] += 1
    return stats


def git_rows():
    if not (APP / ".git").exists():
        return None
    r = subprocess.run(["git", "log", "--date=format-local:%Y-%m-%d %H:%M", "--pretty=%ad\t%s", "--shortstat"],
                       cwd=APP, capture_output=True, text=True, env={"TZ": "Asia/Seoul", "PATH": "/usr/bin:/bin:/opt/homebrew/bin"})
    rows, cur = [], None
    for line in r.stdout.splitlines():
        if "\t" in line:
            cur = line.split("\t", 1)
            rows.append([cur[0], cur[1], "0"])
        elif "changed" in line and rows:
            rows[-1][2] = line.strip().split(" ")[0]
    return rows


def render(src: pathlib.Path) -> str:
    out = [START, "", f"_자동 생성: `python3 scripts/dev_log.py` · 원자료 위치(저장소 밖, 읽기 전용): `{src.relative_to(R) if src.is_relative_to(R) else src}`_", ""]
    out += ["### 자동 표 1 — 실시간 수집 원자료(서울 열린데이터광장 OA-21778 citydata_ppltn, OA-21285 citydata)", "",
            "| 자료 | 장소 | 응답 수 | 첫 수집(KST) | 마지막 수집(KST) | 서울시 자료 기준 시각 범위 | 해석 못 한 줄 |", "|---|---|---:|---|---|---|---:|"]
    if src.exists():
        for (kind, place), s in sorted(scan(src).items()):
            out.append(f"| {kind} | {place} | {s['n']} | {s['first'] or '-'} | {s['last'] or '-'} | {s['dt_min'] or '-'} ~ {s['dt_max'] or '-'} | {s['bad']} |")
    else:
        out.append("| (원자료 폴더 없음) | | | | | | |")
    out += ["", "### 자동 표 2 — 코드 이력(git)", ""]
    rows = git_rows()
    if rows is None:
        out.append("아직 git 저장소가 아니다(운전 스크립트가 첫 커밋 때 만든다).")
    else:
        out += ["| 시각(KST) | 제목 | 바뀐 파일 수 |", "|---|---|---:|"] + [f"| {a} | {b} | {c} |" for a, b, c in rows]
    out += ["", END]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=pathlib.Path, default=DEFAULT_SRC)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    doc = DOC.read_text(encoding="utf-8")
    if START not in doc or END not in doc:
        sys.exit(f"{DOC} 에 자동 구간 표시가 없다")
    new = doc[: doc.index(START)] + render(a.src) + doc[doc.index(END) + len(END):]
    if a.check:
        sys.exit(0 if new == doc else 1)
    DOC.write_text(new, encoding="utf-8")
    print(f"갱신: {DOC.relative_to(APP)}")


if __name__ == "__main__":
    main()
