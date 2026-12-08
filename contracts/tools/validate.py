#!/usr/bin/env python3
"""CI gate for contracts/v0: schemas are valid, examples validate, invalid examples fail,
and structural lints hold (no raw-text fields, mandatory fields, version fields).
Usage: python contracts/tools/validate.py [contracts/v0]"""

import json, sys, pathlib
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "contracts/v0")
schemas = {p.name: json.loads(p.read_text()) for p in sorted(root.glob("*.schema.json"))}
registry = Registry()
for name, s in schemas.items():
    registry = registry.with_resource(
        s["$id"], Resource.from_contents(s, default_specification=DRAFT202012)
    )

errors = []


def validator(schema):
    return Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())


for name, s in schemas.items():
    try:
        Draft202012Validator.check_schema(s)
    except Exception as e:
        errors.append(f"{name}: invalid schema: {e}")

ENTITIES = [
    "finding",
    "decision",
    "event",
    "policy",
    "label",
    "redaction",
    "reason",
    "rule",
    "vault_entry",
    "session",
    "request",
]
for ent in ENTITIES:
    s = schemas[f"{ent}.schema.json"]
    req = s.get("required", [])
    for must in (
        f"{ent.split('_')[0]}_id" if ent != "vault_entry" else "vault_entry_id",
        "schema_version",
    ):
        if must not in req:
            errors.append(f"{ent}: '{must}' must be required")
    if "ext" not in s["properties"]:
        errors.append(f"{ent}: missing 'ext' extension point")
    if s.get("additionalProperties") is not False:
        errors.append(f"{ent}: additionalProperties must be false (strict producers)")

# A5 mandatory fields
f = schemas["finding.schema.json"]["required"]
for must in ("evidence_ref", "detector_version", "detector_id"):
    if must not in f:
        errors.append(f"finding: {must} must be required (A5)")

# Raw-text lint: no free-text-like property names anywhere except detect.schema.json TextPart
FORBIDDEN = {
    "text",
    "content",
    "raw",
    "raw_text_value",
    "value",
    "matched_text",
    "excerpt",
    "snippet",
    "prompt",
    "completion",
    "original",
    "plaintext",
}


def walk(node, path, fname):
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            for k in props:
                if k in FORBIDDEN and fname != "detect.schema.json":
                    errors.append(f"{fname}: raw-text-like property '{k}' at {path}")
        for k, v in node.items():
            walk(v, f"{path}/{k}", fname)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            walk(v, f"{path}[{i}]", fname)


for name, s in schemas.items():
    walk(s, "", name)

# Examples
ex = root / "examples"
for ent in ENTITIES:
    p = ex / f"{ent}.json"
    if not p.exists():
        errors.append(f"missing examples/{ent}.json")
        continue
    v = validator(schemas[f"{ent}.schema.json"])
    items = json.loads(p.read_text())
    for i, item in enumerate(items):
        for e in v.iter_errors(item):
            errors.append(f"examples/{ent}.json[{i}]: {e.message[:160]}")
p = ex / "detect.json"
for i, item in enumerate(json.loads(p.read_text())):
    sch = {"$ref": f"{schemas['detect.schema.json']['$id']}#/$defs/{item['def']}"}
    for e in validator(sch).iter_errors(item["value"]):
        errors.append(f"examples/detect.json[{i}]: {e.message[:160]}")

# Invalid examples must FAIL
for p in sorted((ex / "invalid").glob("*.json")):
    ent = p.name.split(".")[0]
    v = validator(schemas[f"{ent}.schema.json"])
    if not list(v.iter_errors(json.loads(p.read_text()))):
        errors.append(f"invalid/{p.name}: expected failure but validated")

# Findings inside DetectResponse reuse finding.schema.json (cross-file ref sanity)
print(
    f"schemas: {len(schemas)}  entities: {len(ENTITIES)}  invalid-cases: {len(list((ex / 'invalid').glob('*.json')))}"
)
if errors:
    print("FAILED")
    [print(" -", e) for e in errors]
    sys.exit(1)
print("OK")
