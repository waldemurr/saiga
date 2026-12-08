#!/usr/bin/env python3
"""
Generate Python type stubs from JSON Schema contracts.
This script reads all schema files in contracts/v0/ and generates
typed Python code for gateway and detection services.
"""

import json
import os
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from datetime import datetime
import re

SCHEMA_DIR = Path(__file__).parent.parent


def load_schema(filename: str) -> dict:
    """Load a JSON schema file."""
    schema_path = SCHEMA_DIR / filename
    with open(schema_path, "r") as f:
        return json.load(f)


def extract_types(schema: dict, prefix: str = "") -> List[str]:
    """Extract type definitions from schema."""
    types = []

    if "$defs" in schema:
        for def_name, def_schema in schema["$defs"].items():
            type_name = f"{prefix}{def_name}"
            properties = def_schema.get("properties", {})
            required = def_schema.get("required", [])

            # Generate type definition
            type_def = f"\n    class {type_name}(BaseModel):\n"
            for prop_name, prop_schema in properties.items():
                prop_type = infer_type(prop_schema)
                is_required = prop_name in required
                field_def = (
                    f"        {prop_name}: {prop_type}{' = None' if not is_required else ''}"
                )
                type_def += field_def + "\n"

            types.append(type_def)

    return types


def infer_type(schema: dict) -> str:
    """Infer Python type from JSON Schema."""
    if schema.get("type") == "string":
        if schema.get("format") == "date-time":
            return "datetime"
        elif schema.get("pattern"):
            return "str"
        return "str"

    elif schema.get("type") == "integer":
        return "int"

    elif schema.get("type") == "number":
        return "float"

    elif schema.get("type") == "boolean":
        return "bool"

    elif schema.get("type") == "array":
        items = schema.get("items", {})
        item_type = infer_type(items)
        return f"List[{item_type}]"

    elif schema.get("type") == "object":
        return "Dict[str, Any]"

    elif "enum" in schema:
        enum_values = schema["enum"]
        return f"Literal[{', '.join(repr(v) for v in enum_values)}]"

    return "Any"


def generate_contracts():
    """Generate all contract types."""
    print("Generating Python types from JSON Schema contracts...")

    # Generate Finding types
    finding_schema = load_schema("finding.schema.json")
    finding_types = extract_types(finding_schema, "Finding")
    finding_types.insert(0, "\n# Finding types")
    finding_types.append("\n    class FindingId(str):\n        pass")
    finding_types.append("\n    class Finding(FindingId):\n        pass")

    # Generate Decision types
    decision_schema = load_schema("decision.schema.json")
    decision_types = extract_types(decision_schema, "Decision")
    decision_types.insert(0, "\n# Decision types")
    decision_types.append("\n    class DecisionId(str):\n        pass")
    decision_types.append("\n    class Decision(DecisionId):\n        pass")

    # Generate Event types
    event_schema = load_schema("event.schema.json")
    event_types = extract_types(event_schema, "Event")
    event_types.insert(0, "\n# Event types")
    event_types.append("\n    class EventId(str):\n        pass")
    event_types.append("\n    class Event(EventId):\n        pass")

    # Generate Detect types
    detect_schema = load_schema("detect.schema.json")
    detect_types = extract_types(detect_schema, "Detect")
    detect_types.insert(0, "\n# Detect types")
    detect_types.append("\n    class DetectRequest:\n        pass")
    detect_types.append("\n    class DetectResponse:\n        pass")

    # Generate Policy types
    policy_schema = load_schema("policy.schema.json")
    policy_types = extract_types(policy_schema, "Policy")
    policy_types.insert(0, "\n# Policy types")
    policy_types.append("\n    class PolicyId(str):\n        pass")
    policy_types.append("\n    class Policy(PolicyId):\n        pass")

    # Generate common types
    common_types = generate_common_types()

    # Combine all types
    all_types = [
        "# Auto-generated from JSON Schema contracts",
        "# Do not edit manually",
        "from pydantic import BaseModel, Field",
        "from typing import List, Dict, Any, Optional, Literal",
        "from datetime import datetime",
        "",
        common_types,
        "",
        *finding_types,
        "",
        *decision_types,
        "",
        *event_types,
        "",
        *detect_types,
        "",
        *policy_types,
    ]

    # Write to contracts/v0/types.py
    types_path = SCHEMA_DIR.parent / "types.py"
    with open(types_path, "w") as f:
        f.write("\n".join(all_types))

    print(f"Generated types to {types_path}")


def generate_common_types() -> str:
    """Generate common type definitions."""
    common_schema = load_schema("common.schema.json")

    types = [
        "from typing import Literal",
        "",
        "# Common types",
        "",
    ]

    if "$defs" in common_schema:
        for def_name, def_schema in common_schema["$defs"].items():
            type_name = def_name
            properties = def_schema.get("properties", {})
            required = def_schema.get("required", [])

            # Generate type definition
            type_def = f"\n    class {type_name}(str):\n"
            for prop_name, prop_schema in properties.items():
                prop_type = infer_type(prop_schema)
                is_required = prop_name in required
                field_def = (
                    f"        {prop_name}: {prop_type}{' = None' if not is_required else ''}"
                )
                type_def += field_def + "\n"

            types.append(type_def)

    return "\n".join(types)


if __name__ == "__main__":
    generate_contracts()
