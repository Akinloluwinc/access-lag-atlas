"""Zero-dependency JSON Schema validator for Access Lag Atlas contracts.

Supports the Draft 2020-12 subset used across schemas/*.json: type (single or
union), required, additionalProperties, properties, items, minItems, minLength,
enum, and pattern. Runs purely on the Python standard library so CI and agents
never break on missing optional packages.
"""
from __future__ import annotations

import json
import pathlib
import re
from typing import Any

from atlas import SCHEMAS


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_instance(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Return a list of validation error strings (empty when valid)."""
    errors: list[str] = []

    if "type" in schema:
        expected = schema["type"]
        types = [expected] if isinstance(expected, str) else list(expected)
        if not any(_type_matches(value, t) for t in types):
            errors.append(f"{path}: expected type {expected!r}, got {type(value).__name__}")
            return errors

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value {value!r} not in allowed enum {schema['enum']!r}")

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: string length {len(value)} < minLength {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: {value!r} does not match pattern {schema['pattern']!r}")

    elif isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: array length {len(value)} < minItems {schema['minItems']}")
        if "items" in schema:
            item_schema = schema["items"]
            for idx, item in enumerate(value):
                errors.extend(validate_instance(item, item_schema, f"{path}[{idx}]"))

    elif isinstance(value, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}: missing required field {req!r}")
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(props))
            if extra:
                errors.append(f"{path}: unexpected field(s) {extra}")
        for key, prop_schema in props.items():
            if key in value:
                errors.extend(validate_instance(value[key], prop_schema, f"{path}.{key}"))

    return errors


def load_schema(name: str) -> dict[str, Any]:
    path = SCHEMAS / (name if name.endswith(".json") else f"{name}.schema.json")
    return json.loads(path.read_text(encoding="utf-8"))


def validate_rows(rows: list[dict[str, Any]], schema_name: str, max_errors: int = 50) -> list[str]:
    schema = load_schema(schema_name)
    errors: list[str] = []
    for idx, row in enumerate(rows, start=1):
        row_errs = validate_instance(row, schema, f"row[{idx}]")
        errors.extend(row_errs)
        if len(errors) >= max_errors:
            errors.append(f"... truncated after {max_errors} schema errors")
            break
    return errors
