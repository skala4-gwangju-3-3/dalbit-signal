"""계약 시험 도우미: contracts/openapi.yaml 의 응답 스키마로 실제 응답을 jsonschema 검증한다."""
from __future__ import annotations

import functools
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

OPENAPI_PATH = Path(__file__).resolve().parents[2] / "contracts" / "openapi.yaml"


def _fix_off(node: Any) -> Any:
    """PyYAML(YAML 1.1)은 enum 의 `off` 를 False 로 읽는다. 계약의 뜻(문자열 'off')으로 되돌린다."""
    if isinstance(node, dict):
        return {k: (["off" if v is False else _fix_off(v) for v in val] if k == "enum" and isinstance(val, list) else _fix_off(val)) for k, val in node.items()}
    if isinstance(node, list):
        return [_fix_off(x) for x in node]
    return node


@functools.cache
def spec() -> dict[str, Any]:
    return _fix_off(yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8")))  # type: ignore[no-any-return]


@functools.cache
def _registry() -> Registry:
    return Registry().with_resource("urn:spec", Resource.from_contents(spec(), default_specification=DRAFT202012))


def _op(operation_id: str) -> dict[str, Any]:
    for item in spec()["paths"].values():
        for m, op in item.items():
            if m in ("get", "post", "put", "patch", "delete") and op.get("operationId") == operation_id:
                return op  # type: ignore[no-any-return]
    raise KeyError(operation_id)


def validate_response(operation_id: str, status: int, body: Any) -> None:
    op = _op(operation_id)
    resp = op["responses"].get(str(status))
    assert resp is not None, f"{operation_id}: 계약에 없는 상태 코드 {status}"
    if "$ref" in resp:
        resp = spec()["components"]["responses"][resp["$ref"].split("/")[-1]]
    content = resp.get("content", {}).get("application/json")
    if content is None:
        assert body in (None, "", b""), f"{operation_id} {status}: 본문이 없어야 한다"
        return
    schema = content["schema"]
    if "$ref" in schema:
        schema = {"$ref": "urn:spec" + schema["$ref"]}
    else:
        schema = {**schema, "$defs": {}}
    v = Draft202012Validator(schema, registry=_registry(), format_checker=FormatChecker())
    errors = sorted(v.iter_errors(body), key=lambda e: list(e.path))
    assert not errors, f"{operation_id} {status}: " + "; ".join(f"{'/'.join(map(str, e.path))}: {e.message[:120]}" for e in errors[:5])


def validate_schema(name: str, body: Any) -> None:
    v = Draft202012Validator({"$ref": f"urn:spec#/components/schemas/{name}"}, registry=_registry(), format_checker=FormatChecker())
    errors = sorted(v.iter_errors(body), key=lambda e: list(e.path))
    assert not errors, f"{name}: " + "; ".join(f"{'/'.join(map(str, e.path))}: {e.message[:120]}" for e in errors[:5])
