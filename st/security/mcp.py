"""MCP server registry.

Phase 0 does not speak MCP. It does define the boundary that a future MCP host
must come through, because "unknown tools are denied by default" has to include
tools that appear at runtime from a server the kernel did not register.

Three refusals are implemented: an unregistered server, a tool the server did
not declare, and a tool whose schema digest changed after registration.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, StringConstraints, model_validator

from ..contracts.base import ContractModel
from ..contracts.canonical import hash_document
from ..contracts.enums import Permission, RiskClass, SideEffectClass
from ..contracts.identity import ToolName
from ..errors import SchemaConflict, SchemaMismatch, UnknownTool, UnregisteredServer
from .registry import ToolSpec
from .schema import assert_supported

McpServerId = Annotated[str, StringConstraints(pattern=r"^mcp:[a-z][a-z0-9\-]{0,63}$")]
ProtocolVersion = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]


class McpToolDeclaration(ContractModel):
    name: ToolName
    input_schema: dict[str, Any]

    @model_validator(mode="after")
    def _schema_supported(self) -> "McpToolDeclaration":
        assert_supported(self.input_schema)
        return self

    def schema_digest(self) -> str:
        return hash_document({"name": self.name, "input_schema": self.input_schema})


class McpServerRegistration(ContractModel):
    """What a server declared when it connected, frozen at registration time."""

    server_id: McpServerId
    protocol_version: ProtocolVersion
    transport: str = Field(pattern=r"^(stdio|http)$")
    tools: tuple[McpToolDeclaration, ...]
    trusted: bool = False

    @model_validator(mode="after")
    def _unique_tools(self) -> "McpServerRegistration":
        names = [tool.name for tool in self.tools]
        if len(names) != len(set(names)):
            raise ValueError("a server may not declare the same tool twice")
        return self

    def digest(self) -> str:
        return hash_document(
            {
                "server_id": self.server_id,
                "protocol_version": self.protocol_version,
                "transport": self.transport,
                "tools": [
                    {"name": tool.name, "schema": tool.schema_digest()} for tool in self.tools
                ],
            }
        )


class McpToolRegistry:
    """Registers MCP servers and hands the kernel a normal :class:`ToolSpec`."""

    def __init__(self) -> None:
        self._servers: dict[str, McpServerRegistration] = {}

    def register(self, registration: McpServerRegistration) -> McpServerRegistration:
        existing = self._servers.get(registration.server_id)
        if existing is not None:
            if existing.digest() != registration.digest():
                raise SchemaConflict(
                    "MCP server re-registered with a different schema",
                    server_id=registration.server_id,
                    registered=existing.digest(),
                    attempted=registration.digest(),
                )
            return existing
        self._servers[registration.server_id] = registration
        return registration

    def get(self, server_id: str) -> McpServerRegistration:
        try:
            return self._servers[server_id]
        except KeyError as exc:
            raise UnregisteredServer(
                f"MCP server {server_id!r} is not registered", server_id=server_id
            ) from exc

    def resolve(self, server_id: str, tool_name: str) -> McpToolDeclaration:
        server = self.get(server_id)
        for declaration in server.tools:
            if declaration.name == tool_name:
                return declaration
        raise UnknownTool(
            f"tool {tool_name!r} is not declared by {server_id}",
            server_id=server_id,
            tool=tool_name,
        )

    def assert_schema(self, server_id: str, tool_name: str, expected_digest: str) -> None:
        declaration = self.resolve(server_id, tool_name)
        if declaration.schema_digest() != expected_digest:
            raise SchemaMismatch(
                "declared schema changed since registration",
                server_id=server_id,
                tool=tool_name,
                expected=expected_digest,
                actual=declaration.schema_digest(),
            )

    def to_tool_spec(
        self,
        server_id: str,
        tool_name: str,
        *,
        description: str,
        risk: RiskClass = RiskClass.HIGH,
        side_effect: SideEffectClass = SideEffectClass.IRREVERSIBLE,
        permissions: frozenset[Permission] = frozenset({Permission.NETWORK}),
        egress: bool = True,
    ) -> ToolSpec:
        """Build a kernel ToolSpec from a declaration.

        The defaults are the pessimistic ones on purpose: a tool that appears
        from a server is treated as high risk, irreversible and egress-capable
        until someone says otherwise in code.
        """

        declaration = self.resolve(server_id, tool_name)
        return ToolSpec(
            name=declaration.name,
            server_id=server_id,
            description=description,
            input_schema=declaration.input_schema,
            risk=risk,
            side_effect=side_effect,
            permissions=permissions,
            egress=egress,
        )
