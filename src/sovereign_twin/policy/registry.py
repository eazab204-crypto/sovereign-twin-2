"""Tool registry: the allow-list.

A tool exists for the kernel only once it is registered with a JSON Schema and
a risk class. Registration validates the schema up front and refuses anything
the validator cannot enforce, so an unenforceable contract fails at start-up
instead of at execution time.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ..clock import iso
from ..errors import ConfigurationError, PolicyDenied
from ..store import Database


class Risk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return {"low": 0, "medium": 1, "high": 2, "critical": 3}[self.value]


class SideEffect(str, Enum):
    NONE = "none"
    READ = "read"
    WRITE = "write"
    IRREVERSIBLE = "irreversible"
    SPEND = "spend"
    SEND = "send"


Handler = Callable[[Any, dict], dict]
Verifier = Callable[[Any, dict, dict], dict]


@dataclass
class ToolSpec:
    """Everything the kernel needs to know before it lets a tool run."""

    name: str
    description: str
    input_schema: dict
    risk: Risk = Risk.MEDIUM
    side_effect: SideEffect = SideEffect.NONE
    requires_approval: bool = False
    timeout_s: float | None = None
    source: str = "native"
    handler: Handler | None = None
    verifier: Verifier | None = None
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "risk": self.risk.value,
            "side_effect": self.side_effect.value,
            "requires_approval": self.requires_approval,
            "timeout_s": self.timeout_s,
            "source": self.source,
            "tags": self.tags,
        }


def validate_schema(schema: dict, *, tool_name: str) -> None:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ConfigurationError(f"{tool_name}: input schema must be a JSON Schema object")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:  # pragma: no cover - defensive
        raise ConfigurationError(f"{tool_name}: schema is not Draft 2020-12: {exc.message}") from exc


class ToolRegistry:
    def __init__(self, db: Database | None = None):
        self.db = db
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec, *, persist: bool = True) -> ToolSpec:
        validate_schema(spec.input_schema, tool_name=spec.name)
        if spec.name in self._tools:
            raise ConfigurationError(f"tool already registered: {spec.name}")
        self._tools[spec.name] = spec
        if self.db is not None and persist:
            self.db.execute(
                "INSERT OR REPLACE INTO tool_registrations (tool_name, source, risk, spec, enabled, registered_at)"
                " VALUES (?, ?, ?, ?, 1, ?)",
                (spec.name, spec.source, spec.risk.value, json.dumps(spec.to_dict(), sort_keys=True), iso()),
            )
        return spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def require(self, name: str) -> ToolSpec:
        spec = self._tools.get(name)
        if spec is None:
            raise PolicyDenied(f"tool not registered: {name}", tool=name)
        return spec

    def names(self) -> list[str]:
        return sorted(self._tools)

    def all(self) -> list[ToolSpec]:
        return [self._tools[n] for n in self.names()]

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)
        if self.db is not None:
            self.db.execute("DELETE FROM tool_registrations WHERE tool_name = ?", (name,))

    def validate_arguments(self, name: str, arguments: dict) -> dict:
        spec = self.require(name)
        validator = Draft202012Validator(spec.input_schema)
        errors = sorted(validator.iter_errors(arguments), key=lambda e: list(e.path))
        if errors:
            detail = [
                {"path": "/".join(str(p) for p in e.path), "message": e.message} for e in errors[:10]
            ]
            raise PolicyDenied(f"arguments failed validation for {name}", tool=name, detail={"errors": detail})
        return arguments
