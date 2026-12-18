"""목 응답 ↔ openapi 응답 스키마 대응 검사.

validate_contract.py의 [4]는 manifest에 적힌 schema 이름으로만 검사한다.
여기서는 manifest의 (operationId, status)로 openapi.yaml에서 **실제 응답 스키마**를 찾아
그 스키마로 검사한다. 또 아래를 확인한다.
  - manifest의 schema 이름이 openapi 응답 스키마 이름과 같은가
  - manifest의 status가 그 operation에 정의된 응답인가
  - mock/ 폴더의 JSON 파일이 모두 manifest에 걸려 있는가(고아 파일 0)
  - 2xx 본문이 있는 operation마다 2xx 목이 하나 이상 있는가(x-roles=[internal] 은 제외)
  - 모든 operation에 x-roles 가 있고 값이 public·merchant·duty·ops·gu·internal 안인가
  - date-time 형식 검사(rfc3339-validator가 있으면 실제로 검사)

사용: python tools/check_mocks.py [contracts 폴더]   (기본: 이 파일 기준 ../contracts)
"""
import json
import pathlib
import sys

import yaml
from jsonschema import Draft202012Validator
from jsonschema_specifications import REGISTRY as BASE_REGISTRY
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent / "contracts"
spec = yaml.safe_load((ROOT / "openapi.yaml").read_text(encoding="utf-8"))
manifest = json.loads((ROOT / "mock" / "manifest.json").read_text(encoding="utf-8"))

doc = dict(spec)
doc["$id"] = "urn:dalbit:openapi"
reg = Registry().with_resource("urn:dalbit:openapi", Resource.from_contents(doc, default_specification=DRAFT202012)).combine(BASE_REGISTRY)
fc = Draft202012Validator.FORMAT_CHECKER
try:
    import rfc3339_validator  # noqa: F401  (있으면 date-time 형식이 실제로 검사된다)
    dt_checked = "date-time" in fc.checkers
except ImportError:
    dt_checked = False


def resolve(node):
    seen = 0
    while isinstance(node, dict) and "$ref" in node and seen < 10:
        cur = spec
        for part in node["$ref"].lstrip("#/").split("/"):
            cur = cur[part]
        node = cur
        seen += 1
    return node


ops = {}
for path, item in spec["paths"].items():
    for method, op in item.items():
        if isinstance(op, dict) and "operationId" in op:
            ops[op["operationId"]] = (method.upper(), path, op)

problems = []
used_files = set()
for m in manifest["responses"]:
    oid, status, f = m["operationId"], str(m["status"]), m["file"]
    if oid not in ops:
        problems.append(f"unknown operationId {oid}")
        continue
    method, path, op = ops[oid]
    resp = op.get("responses", {}).get(status) or op.get("responses", {}).get(status[0] + "XX")
    if resp is None:
        problems.append(f"{oid} {status}: openapi에 이 상태 코드 응답이 없음")
        continue
    resp = resolve(resp)
    content = resp.get("content", {})
    if f is None:
        if content:
            problems.append(f"{oid} {status}: 본문 있는 응답인데 file=null")
        continue
    used_files.add(f)
    js = content.get("application/json") or content.get("application/problem+json")
    if not js:
        problems.append(f"{oid} {status}: openapi 응답에 JSON 본문 없음, 목 파일 {f}")
        continue
    sch = js["schema"]
    ref_name = sch.get("$ref", "").split("/")[-1] if "$ref" in sch else None
    if ref_name and ref_name != m["schema"]:
        problems.append(f"{oid} {status}: manifest schema={m['schema']} ≠ openapi {ref_name}")
    data = json.loads((ROOT / "mock" / f).read_text(encoding="utf-8"))
    target = {"$ref": f"urn:dalbit:openapi#/paths/{path.replace('~', '~0').replace('/', '~1')}/{method.lower()}/responses/{status}"}
    # 응답 객체 자체가 $ref일 수 있으므로 스키마를 직접 감싼다
    v = Draft202012Validator({"$ref": "urn:dalbit:openapi#/components/schemas/" + ref_name} if ref_name else dict(sch, **{"$id": "urn:inline"}),
                             registry=reg, format_checker=fc)
    errs = list(v.iter_errors(data))
    for e in errs[:3]:
        problems.append(f"{oid} {status} {f}: {list(e.absolute_path)[:6]} {e.message[:160]}")
    print(f"{'OK ' if not errs else 'BAD'} {method:6} {path:48} {status} {m.get('scenario','')[:18]:18} {f}")

all_files = {p.name for p in (ROOT / "mock").glob("*.json")} - {"manifest.json"}
orphans = sorted(all_files - used_files)
if orphans:
    problems.append(f"manifest에 없는 목 파일: {orphans}")

no_default = []
for oid, (method, path, op) in ops.items():
    ok2 = [s for s in op.get("responses", {}) if s.startswith("2")]
    has_body = any(resolve(op["responses"][s]).get("content") for s in ok2)
    if not has_body:
        continue
    if not any(m["operationId"] == oid and str(m["status"]).startswith("2") for m in manifest["responses"]):
        if op.get("x-roles") == ["internal"]:
            continue  # 브라우저가 부르지 않는 내부 경로는 목이 없어도 된다
        no_default.append(f"{method} {path} ({oid})")
        problems.append(f"2xx 목 없음: {method} {path} ({oid})")

ALLOWED_ROLES = {"public", "merchant", "duty", "ops", "gu", "internal"}
for oid, (method, path, op) in ops.items():
    xr = op.get("x-roles")
    if not xr or not set(xr) <= ALLOWED_ROLES:
        problems.append(f"x-roles 없음/틀림: {oid} {xr}")

print(f"\nentries={len(manifest['responses'])} files={len(all_files)} orphans={len(orphans)} date-time_checked={dt_checked}")
print("2xx 본문 있는데 목 없음:", no_default or "없음")
print("문제:", len(problems))
for p in problems:
    print("  -", p)
sys.exit(1 if problems else 0)
