"""openapi.yaml 검사: (1) 공식 OAS 3.1 스키마(schema-base: 스키마 객체까지 2020-12로 검사) (2) $ref 전부 해석
(3) 스키마마다 Draft 2020-12 메타 검사 (4) mock/manifest.json의 예시가 해당 스키마를 통과하는지."""
import json, sys, pathlib, yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

SCR = pathlib.Path(__file__).parent / "oas31"
CONTRACT_DIR = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent / "contracts"
spec = yaml.safe_load((CONTRACT_DIR / "openapi.yaml").read_text(encoding="utf-8"))

# 1) 공식 스키마
base = json.loads((SCR / "oas31base.json").read_text(encoding="utf-8"))
plain = json.loads((SCR / "oas31.json").read_text(encoding="utf-8"))
from jsonschema_specifications import REGISTRY as BASE_REGISTRY
extra = [json.loads((SCR / f).read_text(encoding="utf-8")) for f in ("oas31dialect.json", "oas31meta.json")]
reg = Registry().with_resources([
    (plain["$id"], Resource.from_contents(plain, default_specification=DRAFT202012)),
    (base["$id"], Resource.from_contents(base, default_specification=DRAFT202012)),
] + [(x["$id"], Resource.from_contents(x, default_specification=DRAFT202012)) for x in extra]).combine(BASE_REGISTRY)
errs = []
for name, sch in (("oas31", plain), ("oas31-base", base)):
    v = Draft202012Validator(sch, registry=reg)
    e = sorted(v.iter_errors(spec), key=lambda x: list(x.path))
    print(f"[1] {name}: errors={len(e)}")
    for x in e[:10]:
        print("   ", list(x.path)[:6], x.message[:200])
    errs += e

# 2) $ref 해석
def walk(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "$ref":
                yield path, v
            else:
                yield from walk(v, f"{path}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from walk(v, f"{path}/{i}")
bad = []
for p, ref in walk(spec):
    node = spec
    try:
        for part in ref.lstrip("#/").split("/"):
            node = node[part]
    except Exception:
        bad.append((p, ref))
print(f"[2] $ref count={sum(1 for _ in walk(spec))} unresolved={len(bad)}", bad[:5])

# 3) 각 스키마 메타 검사
schemas = spec["components"]["schemas"]
meta_bad = 0
for n, s in schemas.items():
    try:
        Draft202012Validator.check_schema(s)
    except Exception as e:  # noqa
        meta_bad += 1; print("   meta", n, str(e)[:200])
print(f"[3] schemas={len(schemas)} meta_invalid={meta_bad}")

# 4) 목 예시 검사
doc = dict(spec); doc["$id"] = "urn:dalbit:openapi"
sreg = Registry().with_resource("urn:dalbit:openapi", Resource.from_contents(doc, default_specification=DRAFT202012)).combine(BASE_REGISTRY)
manifest = json.loads((CONTRACT_DIR / "mock" / "manifest.json").read_text(encoding="utf-8"))
mock_bad = 0
for m in manifest["responses"]:
    if m["file"] is None:
        continue
    data = json.loads((CONTRACT_DIR / "mock" / m["file"]).read_text(encoding="utf-8"))
    v = Draft202012Validator({"$ref": f"urn:dalbit:openapi#/components/schemas/{m['schema']}"}, registry=sreg,
                             format_checker=Draft202012Validator.FORMAT_CHECKER)
    e = list(v.iter_errors(data))
    status = "OK" if not e else f"FAIL {len(e)}"
    if e:
        mock_bad += 1
    print(f"[4] {m['file']:<40} {m['schema']:<22} {status}")
    for x in e[:5]:
        print("     ", list(x.absolute_path)[:8], x.message[:220])
# operationId가 manifest에 있는지
ops = {op["operationId"] for p in spec["paths"].values() for k, op in p.items() if isinstance(op, dict) and "operationId" in op}
missing = [m["operationId"] for m in manifest["responses"] if m["operationId"] not in ops]
print(f"[4] mocks={len(manifest['responses'])} failing={mock_bad} unknown_operationId={missing}")
print("ops without mock:", sorted(ops - {m['operationId'] for m in manifest['responses']}))
sys.exit(1 if (errs or bad or meta_bad or mock_bad or missing) else 0)
