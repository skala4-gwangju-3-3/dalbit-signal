"""녹화 응답 재생(AI_MODE=recorded). `qa/ai/recorded/*.jsonl` 의 줄: {"text_hash": sha256(정규화·가린 글) 16진수, "id", "jev": {...}, "summary_ko"}.

원문은 저장하지 않는다(키와 결과만). 파일이 없으면(예: 배포 번들) 빈 사전이라 mock으로 떨어진다.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from app.domain.ai.intake import mask_pii_regex, normalize

_cache: dict[str, dict[str, Any]] | None = None


def recorded_dir() -> Path:
    p = os.environ.get("AI_RECORDED_DIR")
    return Path(p) if p else Path(__file__).resolve().parents[4] / "qa" / "ai" / "recorded"


def text_key(raw_or_masked: str) -> str:
    """서버가 AI로 보내는 글(정규화 → 정규식 가림)의 해시. 이미 가린 글을 넣어도 같은 값이 된다."""
    masked, _ = mask_pii_regex(normalize(raw_or_masked))
    return hashlib.sha256(normalize(masked).encode()).hexdigest()


def load(force: bool = False) -> dict[str, dict[str, Any]]:
    global _cache
    if _cache is not None and not force:
        return _cache
    out: dict[str, dict[str, Any]] = {}
    d = recorded_dir()
    if d.is_dir():
        for f in sorted(d.glob("*.jsonl")):
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(ln)
                    out[row["text_hash"]] = row
                except (ValueError, KeyError):
                    continue
    _cache = out
    return out


def lookup(masked_text: str) -> dict[str, Any] | None:
    return load().get(text_key(masked_text))


def convert_results(results_jsonl: Path, out_jsonl: Path, model: str = "jev-1.14.0") -> int:
    """ai_시험/results.jsonl → 재생용. 반환: 쓴 줄 수."""
    n = 0
    with out_jsonl.open("w", encoding="utf-8") as w:
        for ln in results_jsonl.read_text(encoding="utf-8").splitlines():
            r = json.loads(ln)
            j = r.get("jev") or {}
            if "error" in j or not j.get("category"):
                continue
            jev = {
                "category": j["category"], "cat_p": j["cat_p"], "urgency": j["urgency"], "urg_p": j["urg_p"],
                "manipulation_p": j["manipulation_p"], "abuse_p": j["abuse_p"], "pii_p": j["pii_p"], "spam_p": j["spam_p"],
                "tokens_in": j.get("in_tok", 0), "latency_ms": int(j.get("ms", 0)), "model": j.get("model_returned") or model,
            }
            lu = r.get("luna") or {}
            row = {"text_hash": text_key(r["text"]), "id": r["id"], "set": r["set"], "jev": jev, "summary_ko": lu.get("summary_ko")}
            w.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n
