"""유료 호출 장부. AI_COST_LEDGER(파일 경로)가 있을 때만 한 줄 JSON을 덧붙인다(Vercel엔 파일이 없어 생략)."""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path


def append(model: str, tokens_in: int, tokens_out: int, cost_usd: float, stage: str | None = None, path: str | Path | None = None) -> bool:
    p = path or os.environ.get("AI_COST_LEDGER")
    if not p:
        return False
    line = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "stage": stage or os.environ.get("AI_STAGE") or "server",
        "model": model, "tokens_in": int(tokens_in), "tokens_out": int(tokens_out), "cost_usd": round(float(cost_usd), 8),
    }
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        return False
    return True


def total(path: str | Path) -> float:
    """장부 합계(USD). 파일이 없으면 0. 깨진 줄은 건너뛴다."""
    s = 0.0
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                try:
                    s += float(json.loads(ln).get("cost_usd", 0) or 0)
                except (ValueError, AttributeError):
                    continue
    except OSError:
        return 0.0
    return s
