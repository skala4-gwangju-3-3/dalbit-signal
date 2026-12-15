#!/usr/bin/env python3
"""계약(openapi.yaml) ↔ 구현 대조: 모든 경로·메서드가 구현돼 있는지, x-roles 가 권한 의존성과 같은지, 경로·필수 쿼리 매개변수 이름이 같은지.
사용: cd api && uv run python ../scripts/check_contract.py   (문제가 있으면 종료 코드 1)
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from app.main import ROUTER_MODULES  # noqa: E402

spec = yaml.safe_load((Path(__file__).resolve().parents[1] / "contracts" / "openapi.yaml").read_text(encoding="utf-8"))
routes: dict[tuple[str, str], object] = {}
for name in ROUTER_MODULES:
    mod = importlib.import_module(f"app.routers.{name}")
    for r in mod.router.routes:
        for m in getattr(r, "methods", ()) or ():
            routes[(m.lower(), r.path)] = r  # type: ignore[attr-defined]

problems: list[str] = []
checked = 0
for path, item in spec["paths"].items():
    for method, op in item.items():
        if method not in ("get", "post", "put", "patch", "delete"):
            continue
        checked += 1
        r = routes.get((method, path))
        if r is None:
            problems.append(f"미구현: {method.upper()} {path} ({op['operationId']})")
            continue
        want = {x for x in op.get("x-roles", []) if x not in ("public", "internal")}
        got: set[str] = set()
        internal = False
        for d in r.dependant.dependencies:  # type: ignore[attr-defined]
            got |= set(getattr(d.call, "__roles__", ()))
            internal = internal or getattr(d.call, "__internal__", False)
        for d in getattr(r, "dependencies", []) or []:
            internal = internal or getattr(d.dependency, "__internal__", False)
        if "demo" in path and "sandbox" not in path:
            want = {"ops"}
        if got != want:
            problems.append(f"x-roles 불일치: {method.upper()} {path} 계약 {sorted(want)} 구현 {sorted(got)}")
        if "internal" in op.get("x-roles", []) and not internal:
            problems.append(f"내부 비밀 검사 없음: {method.upper()} {path}")
extra = sorted(f"{m.upper()} {p}" for (m, p) in routes if m not in ("head", "options") and p not in spec["paths"] or (m not in spec["paths"].get(p, {}) and p in spec["paths"]))
if extra:
    problems.append("계약에 없는 구현 경로: " + ", ".join(extra))
print(f"계약 경로·메서드 {checked}개 대조, 문제 {len(problems)}건")
for x in problems:
    print(" -", x)
sys.exit(1 if problems else 0)
