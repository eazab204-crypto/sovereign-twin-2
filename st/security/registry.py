"""Tool registry: the only source of truth for what may run.

Default deny is implemented here, structurally. A tool that is not in this
registry cannot be described, cannot be validated and cannot be authorised; the
kernel has no code path that executes a name it did not register.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, StringConstraints, field_validator, model_validator

from ..contracts.base import ContractModel
from ..contracts.canonical import hash_document
from ..contracts.enums import Permission, RiskClass, SideEffectClass
from ..contracts.identity import ServerId, ToolIdentity, ToolName, VersionString
from ..errors import PermissionDenied, SchemaConflict, ToolNotRegistered
from .schema import assert_supported, validate_instance

ToolDescription = Annotated[str, StringConstraints(min_length=1, max_length=500)]


class ToolSpec(ContractModel):
    """Everything the kernel needs to know about a tool before it may run.

    ``side_effect`` and ``supports_side_effect_verification`` are recovery
    inputs, not documentation: the executor reads them to decide whether an
    interrupted call may be retried.
    """

    name: ToolName
    server_id: ServerId = "native"
    version: VersionString = "1.0.0"
    description: ToolDescription
    input_schema: dict[str, Any]
    risk: RiskClass = RiskClass.MEDIUM
    side_effect: SideEffectClass = SideEffectClass.IRREVERSIBLE
    permissions: frozenset[Permission] = frozenset()
    reversible: bool = False
    supports_side_effect_verification: bool = False
    egress: bool = False

    @field_validator("input_schema")
    @classmethod
    def _schema_supported(cls, value: dict[str, Any]) -> dict[str, Any]:
        assert_supported(value)
        if value.get("type") != "object":
            raise ValueError("a tool input schema must describe an object")
        return value

    @model_validator(mode="after")
    def _sandbox_non_negotiable(self) -> "ToolSpec":
        if Permission.SHELL_UNSANDBOXED in self.permissions:
            raise ValueError(
                "unsandboxed shell cannot be registered: sandbox-only is not negotiable"
            )
        if self.side_effect is SideEffectClass.IRREVERSIBLE and not self.supports_side_effect_verification:
            # Allowed, but recorded loudly: such a tool can end up needing a human.
            object.__setattr__(self, "reversible", False)
        return self

    def schema_digest(self) -> str:
        return hash_document(
            {
                "name": self.name,
                "server_id": self.server_id,
                "version": self.version,
                "input_schema": self.input_schema,
            }
        )

    def identity(self) -> ToolIdentity:
        return ToolIdentity(
            name=self.name,
            server_id=self.server_id,
            version=self.version,
            schema_digest=self.schema_digest(),
            risk=self.risk,
            side_effect=self.side_effect,
        )

    def validate_arguments(self, arguments: dict[str, Any]) -> dict[str, Any]:
        problems = validate_instance(self.input_schema, arguments)
        if problems:
            raise PermissionDenied(
                "tool arguments failed schema validation",
                tool=self.name,
                problems=problems[:10],
            )
        return arguments


class ToolRegistry:
    """In-process registry. Persisted as ``tool.registered`` events at startup."""

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> ToolSpec:
        existing = self._specs.get(spec.name)
        if existing is not None:
            if existing.schema_digest() != spec.schema_digest():
                raise SchemaConflict(
                    "a different schema is already registered under this tool name",
                    tool=spec.name,
                    registered=existing.schema_digest(),
                    attempted=spec.schema_digest(),
                )
            return existing
        self._specs[spec.name] = spec
        return spec

    def get(self, name: str) -> ToolSpec:
        try:
            return self._specs[name]
        except KeyError as exc:
            raise ToolNotRegistered(f"tool {name!r} is not registered", tool=name) from exc

    def __contains__(self, name: object) -> bool:
        return name in self._specs

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(self._specs[name] for name in self.names())

    def __len__(self) -> int:
        return len(self._specs)
