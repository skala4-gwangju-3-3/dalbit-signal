"""contracts/openapi.yaml의 components.schemas를 jsonschema로 검증하는 작은 도우미."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, FormatChecker

OPENAPI = Path(__file__).resolve().parents[3] / "contracts" / "openapi.yaml"


@lru_cache(maxsize=1)
def _components() -> dict[str, Any]:
    return yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))["components"]


def errors(schema_name: str, instance: Any) -> list[str]:
    """계약 스키마(예: 'SignalBoard')에 맞지 않는 곳의 목록. 비어 있으면 통과."""
    v = Draft202012Validator({"$ref": f"#/components/schemas/{schema_name}", "components": _components()}, format_checker=FormatChecker())
    return [f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message[:200]}" for e in v.iter_errors(instance)]


def assert_valid(schema_name: str, instance: Any) -> None:
    errs = errors(schema_name, instance)
    assert not errs, f"{schema_name} 계약 위반 {len(errs)}건: {errs[:5]}"
