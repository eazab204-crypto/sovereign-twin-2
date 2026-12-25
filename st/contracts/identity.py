"""Actor, agent and tool identity.

Identity is a value, not a database row: a receipt must be able to say who acted
without a join. ``ActorIdentity`` is deliberately small so it can sit inside
every event envelope without bloating the chain.
"""

from __future__ import annotations

import re

from pydantic import Field, StringConstraints, field_validator
from typing import Annotated

from ..ids import AgentId
from .base import ContractModel
from .canonical import is_hash
from .enums import ActorKind, RiskClass, SideEffectClass

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_:.\-]{0,127}$")

ActorIdentifier = Annotated[str, StringConstraints(pattern=_IDENTIFIER.pattern)]
ToolName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")]
ServerId = Annotated[str, StringConstraints(pattern=r"^(native|mcp:[a-z][a-z0-9_\-]{0,63})$")]
VersionString = Annotated[str, StringConstraints(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+([\-\+][0-9A-Za-z.\-]+)?$")]


class ActorIdentity(ContractModel):
    """Who performed an action. ``owner`` is the human; everything else is code."""

    kind: ActorKind
    identifier: ActorIdentifier
    display_name: str | None = Field(default=None, max_length=128)

    @classmethod
    def owner(cls, name: str = "owner") -> "ActorIdentity":
        return cls(kind=ActorKind.OWNER, identifier=name)

    @classmethod
    def kernel(cls, component: str = "kernel") -> "ActorIdentity":
        return cls(kind=ActorKind.KERNEL, identifier=f"kernel:{component}")

    @classmethod
    def agent(cls, role: str) -> "ActorIdentity":
        return cls(kind=ActorKind.AGENT, identifier=f"agent:{role}")


class AgentIdentity(ContractModel):
    """A worker the kernel can delegate to. Not a model and not a provider."""

    agent_id: AgentId
    role: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,31}$")]
    display_name: str | None = Field(default=None, max_length=128)
    capabilities: tuple[str, ...] = ()

    def as_actor(self) -> ActorIdentity:
        return ActorIdentity(kind=ActorKind.AGENT, identifier=f"agent:{self.role}")


class ToolIdentity(ContractModel):
    """The tool a request targets, pinned to the schema it was registered with.

    Pinning the digest means a tool whose schema changed underneath an approved
    action cannot be executed as if nothing happened.
    """

    name: ToolName
    server_id: ServerId = "native"
    version: VersionString = "1.0.0"
    schema_digest: str = Field(description="sha256: digest of the tool's input schema")
    risk: RiskClass = RiskClass.LOW
    side_effect: SideEffectClass = SideEffectClass.NONE

    @field_validator("schema_digest")
    @classmethod
    def _check_digest(cls, value: str) -> str:
        if not is_hash(value):
            raise ValueError(f"schema_digest must be a sha256 hash, got {value!r}")
        return value
