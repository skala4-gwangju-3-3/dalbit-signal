"""서버(DB app.ai_calls)에서 일어난 유료 AI 호출을 장부(ai_cost.jsonl)에 반영한다. 멱등: 마지막으로 옮긴 id를 상태 파일에 적는다.

  cd api && uv run python ../scripts/sync_ai_ledger.py --load-env            # 반영
  cd api && uv run python ../scripts/sync_ai_ledger.py --load-env --dry-run  # 보기만

대상: cache_hit=false 이고 cost_usd>0 인 줄(env 전체, prod 포함). stage 는 'server_<env>'(예: server_prod).
본문·키는 읽지도 쓰지도 않는다(ai_calls에는 숫자만 있다).
"""
# ruff: noqa: E501
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
R = HERE.parents[1]
# 장부 파일: AI_COST_LEDGER(API가 쓰는 것과 같은 변수). 상태 파일은 장부와 같은 폴더에 둔다.
LEDGER = Path(os.environ.get("AI_COST_LEDGER") or R / "data" / "ai_cost.jsonl")
STATE = Path(os.environ.get("AI_LEDGER_STATE") or LEDGER.parent / "ai_ledger_sync.state.json")
ENV_FILE = Path(os.environ.get("DALBIT_SECRETS") or HERE.parent / ".env")  # 비밀 파일(.env)
NEEDED = ("SUPABASE_PROJECT_REF", "SUPABASE_DB_PASSWORD", "SUPABASE_POOLER_HOST")


def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for ln in ENV_FILE.read_text(encoding="utf-8").splitlines():
        k, _, v = ln.partition("=")
        if k.strip() in NEEDED and not os.environ.get(k.strip()):
            os.environ[k.strip()] = v.strip().strip("\"'")


def last_id(state: Path) -> int:
    try:
        return int(json.loads(state.read_text(encoding="utf-8"))["last_id"])
    except (OSError, ValueError, KeyError):
        return 0


def sync(ledger: Path = LEDGER, state: Path = STATE, dry_run: bool = False, exclude: frozenset[int] = frozenset()) -> dict[str, float | int]:
    import psycopg

    url = (f"postgresql://postgres.{os.environ['SUPABASE_PROJECT_REF']}:{quote(os.environ['SUPABASE_DB_PASSWORD'], safe='')}"
           f"@{os.environ['SUPABASE_POOLER_HOST']}:6543/postgres?sslmode=require")
    since = last_id(state)
    with psycopg.connect(url, connect_timeout=10, prepare_threshold=None) as c:
        rows = c.execute(
            "select id, env, model, tokens_in, tokens_out, cost_usd, created_at from app.ai_calls "
            "where id > %s and cache_hit = false and cost_usd > 0 order by id",
            (since,),
        ).fetchall()
        max_seen = c.execute("select coalesce(max(id), 0) from app.ai_calls").fetchone()[0]  # type: ignore[index]
    rows = [r for r in rows if int(r[0]) not in exclude]  # 이미 다른 단계가 장부에 직접 적은 호출(중복 방지)
    total = sum(float(r[5]) for r in rows)
    if not dry_run:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        if rows:
            with ledger.open("a", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps({
                        "ts": r[6].isoformat(timespec="seconds"), "stage": f"server_{r[1]}", "model": r[2],
                        "tokens_in": r[3], "tokens_out": r[4], "cost_usd": float(r[5]), "call_id": r[0],
                    }, ensure_ascii=False) + "\n")
        state.write_text(json.dumps({"last_id": max(int(max_seen), since)}), encoding="utf-8")
    return {"added": len(rows), "added_cost_usd": round(total, 8), "last_id": max(int(max_seen), since)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=str(LEDGER))
    ap.add_argument("--state", default=str(STATE))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--load-env", action="store_true")
    ap.add_argument("--exclude-ids", default="", help="장부에 이미 직접 적힌 ai_calls id(쉼표). 예: 850,851,852")
    a = ap.parse_args()
    if a.load_env:
        load_env()
    missing = [k for k in NEEDED if not os.environ.get(k)]
    if missing:
        print("필요한 환경 변수 없음:", ", ".join(missing), file=sys.stderr)
        return 2
    print(json.dumps(sync(Path(a.ledger), Path(a.state), a.dry_run, frozenset(int(x) for x in a.exclude_ids.split(",") if x.strip())), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
