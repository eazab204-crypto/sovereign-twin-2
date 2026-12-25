"""A deliberately small JSON Schema subset.

The kernel validates tool arguments itself rather than trusting a tool to do it.
Only a fixed subset of JSON Schema is supported, and a schema that uses anything
outside that subset is refused at registration. That is the fail-closed choice:
a keyword the validator silently ignored would be a validation gap nobody
notices until a bad argument reaches a real tool.
"""

from __future__ import annotations

import re
from typing import Any

from ..errors import SchemaConflict

SUPPORTED_KEYWORDS = frozenset(
    {
        "type",
        "properties",
        "required",
        "additionalProperties",
        "enum",
        "const",
        "pattern",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "items",
        "minItems",
        "maxItems",
        "description",
        "title",
        "default",
        "format",
    }
)

SUPPORTED_TYPES = frozenset({"object", "array", "string", "integer", "number", "boolean", "null"})

_TYPE_MAP: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list, tuple),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


def assert_supported(schema: dict[str, Any], path: str = "<root>") -> None:
    """Raise :class:`SchemaConflict` if ``schema`` uses anything unsupported."""

    if not isinstance(schema, dict):
        raise SchemaConflict(f"{path}: schema must be an object", path=path)
    unknown = set(schema) - SUPPORTED_KEYWORDS
    if unknown:
        raise SchemaConflict(
            f"{path}: unsupported JSON Schema keyword(s): {', '.join(sorted(unknown))}",
            path=path,
            keywords=sorted(unknown),
        )
    declared_type = schema.get("type")
    if declared_type is not None:
        if isinstance(declared_type, list):
            raise SchemaConflict(f"{path}: union types are not supported", path=path)
        if declared_type not in SUPPORTED_TYPES:
            raise SchemaConflict(f"{path}: unsupported type {declared_type!r}", path=path)
    for name, subschema in (schema.get("properties") or {}).items():
        assert_supported(subschema, f"{path}.properties.{name}")
    if "items" in schema:
        assert_supported(schema["items"], f"{path}.items")
    if "additionalProperties" in schema and isinstance(schema["additionalProperties"], dict):
        assert_supported(schema["additionalProperties"], f"{path}.additionalProperties")


def validate_instance(schema: dict[str, Any], instance: Any, path: str = "<value>") -> list[str]:
    """Return a list of human-readable problems; empty means valid."""

    problems: list[str] = []
    declared = schema.get("type")
    if declared is not None:
        expected = _TYPE_MAP[declared]
        # bool is an int subclass in Python; keep the two apart.
        if declared in {"integer", "number"} and isinstance(instance, bool):
            return [f"{path}: expected {declared}, got boolean"]
        if not isinstance(instance, expected):
            return [f"{path}: expected {declared}, got {type(instance).__name__}"]

    if "const" in schema and instance != schema["const"]:
        problems.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        problems.append(f"{path}: must be one of {schema['enum']!r}")

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            problems.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            problems.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            problems.append(f"{path}: does not match {schema['pattern']!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            problems.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            problems.append(f"{path}: above maximum {schema['maximum']}")

    if isinstance(instance, dict):
        properties = schema.get("properties") or {}
        for name in schema.get("required") or ():
            if name not in instance:
                problems.append(f"{path}: missing required property {name!r}")
        additional = schema.get("additionalProperties", True)
        for name, value in instance.items():
            if name in properties:
                problems.extend(validate_instance(properties[name], value, f"{path}.{name}"))
            elif additional is False:
                problems.append(f"{path}: unexpected property {name!r}")
            elif isinstance(additional, dict):
                problems.extend(validate_instance(additional, value, f"{path}.{name}"))

    if isinstance(instance, (list, tuple)):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            problems.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            problems.append(f"{path}: more than {schema['maxItems']} items")
        if "items" in schema:
            for index, item in enumerate(instance):
                problems.extend(validate_instance(schema["items"], item, f"{path}[{index}]"))

    return problems
