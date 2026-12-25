"""Schema validation: tool arguments, JSON Schema subset, payload migration."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from st.contracts.action import ActionRequest
from st.contracts.approval import ApprovalRequest
from st.contracts.event import EventEnvelope
from st.contracts.task import Project, Task
from st.contracts.versioning import migrate_event_payload
from st.errors import (
    PermissionDenied,
    SchemaConflict,
    SchemaMismatch,
    ToolNotRegistered,
    UnknownTool,
    UnregisteredServer,
    UnsupportedSchemaVersion,
)
from st.security.mcp import McpServerRegistration, McpToolDeclaration, McpToolRegistry
from st.security.registry import ToolRegistry
from st.security.schema import assert_supported, validate_instance
from st.contracts.enums import Permission, RiskClass, SideEffectClass
from tests.conftest import ECHO_SCHEMA, echo_spec


def test_contract_models_expose_json_schemas() -> None:
    for model in (Task, Project, ActionRequest, ApprovalRequest, EventEnvelope):
        schema = model.model_json_schema()
        assert schema["type"] == "object"
        assert schema["properties"]


def test_unsupported_json_schema_keyword_is_refused() -> None:
    with pytest.raises(SchemaConflict):
        assert_supported({"type": "object", "anyOf": [{"type": "string"}]})
    with pytest.raises(SchemaConflict):
        echo_spec(input_schema={"type": "object", "oneOf": [{"type": "object"}]})


def test_tool_schema_must_describe_an_object() -> None:
    with pytest.raises(ValidationError):
        echo_spec(input_schema={"type": "string"})


def test_argument_validation_catches_missing_and_extra_fields() -> None:
    spec = echo_spec()
    assert spec.validate_arguments({"text": "hello"}) == {"text": "hello"}
    with pytest.raises(PermissionDenied):
        spec.validate_arguments({})
    with pytest.raises(PermissionDenied):
        spec.validate_arguments({"text": "hello", "extra": 1})
    with pytest.raises(PermissionDenied):
        spec.validate_arguments({"text": 42})
    with pytest.raises(PermissionDenied):
        spec.validate_arguments({"text": ""})


def test_numeric_bounds_are_enforced() -> None:
    schema = {
        "type": "object",
        "properties": {"amount": {"type": "integer", "minimum": 1, "maximum": 10}},
        "required": ["amount"],
        "additionalProperties": False,
    }
    assert validate_instance(schema, {"amount": 5}) == []
    assert validate_instance(schema, {"amount": 0})
    assert validate_instance(schema, {"amount": 11})
    assert validate_instance(schema, {"amount": True})


def test_schema_digest_is_stable_and_changes_with_the_schema() -> None:
    first = echo_spec()
    second = echo_spec()
    assert first.schema_digest() == second.schema_digest()
    changed = echo_spec(
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string"}, "lang": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        }
    )
    assert changed.schema_digest() != first.schema_digest()


def test_registry_rejects_conflicting_schemas_and_unknown_tools() -> None:
    registry = ToolRegistry()
    spec = echo_spec()
    registry.register(spec)
    assert registry.register(echo_spec()) is spec  # identical registration is a no-op
    assert "demo.echo" in registry
    with pytest.raises(SchemaConflict):
        registry.register(
            echo_spec(
                input_schema={
                    "type": "object",
                    "properties": {"other": {"type": "string"}},
                    "required": ["other"],
                }
            )
        )
    with pytest.raises(ToolNotRegistered):
        registry.get("demo.nope")


def test_unsandboxed_shell_cannot_be_registered() -> None:
    with pytest.raises(ValidationError):
        echo_spec(permissions=frozenset({Permission.SHELL_UNSANDBOXED}))


def test_unknown_permission_string_is_rejected() -> None:
    with pytest.raises(ValidationError):
        echo_spec(permissions=frozenset({"fs.teleport"}))


# --- MCP boundary ------------------------------------------------------------


def declaration(name: str = "search", schema: dict | None = None) -> McpToolDeclaration:
    return McpToolDeclaration(
        name=name,
        input_schema=schema
        or {
            "type": "object",
            "properties": {"q": {"type": "string"}},
            "required": ["q"],
            "additionalProperties": False,
        },
    )


def test_mcp_unknown_server_and_tool_are_refused() -> None:
    registry = McpToolRegistry()
    with pytest.raises(UnregisteredServer):
        registry.resolve("mcp:files", "search")

    registration = McpServerRegistration(
        server_id="mcp:files",
        protocol_version="2026-07-28",
        transport="stdio",
        tools=(declaration(),),
    )
    registry.register(registration)
    assert registry.resolve("mcp:files", "search").name == "search"
    with pytest.raises(UnknownTool):
        registry.resolve("mcp:files", "delete_everything")


def test_mcp_schema_change_is_detected() -> None:
    registry = McpToolRegistry()
    registration = McpServerRegistration(
        server_id="mcp:files",
        protocol_version="2026-07-28",
        transport="stdio",
        tools=(declaration(),),
    )
    registry.register(registration)
    digest = declaration().schema_digest()
    registry.assert_schema("mcp:files", "search", digest)

    with pytest.raises(SchemaMismatch):
        registry.assert_schema("mcp:files", "search", "sha256:" + "0" * 64)

    conflicting = McpServerRegistration(
        server_id="mcp:files",
        protocol_version="2026-07-28",
        transport="stdio",
        tools=(declaration(schema={"type": "object", "properties": {"q": {"type": "integer"}}}),),
    )
    with pytest.raises(SchemaConflict):
        registry.register(conflicting)


def test_mcp_tool_spec_defaults_are_pessimistic() -> None:
    registry = McpToolRegistry()
    registry.register(
        McpServerRegistration(
            server_id="mcp:files",
            protocol_version="2026-07-28",
            transport="stdio",
            tools=(declaration(),),
        )
    )
    spec = registry.to_tool_spec("mcp:files", "search", description="remote search")
    assert spec.risk is RiskClass.HIGH
    assert spec.side_effect is SideEffectClass.IRREVERSIBLE
    assert spec.egress is True


# --- payload versioning ------------------------------------------------------


def test_legacy_task_payload_is_migrated_forward() -> None:
    legacy = {
        "task": {
            "task_id": "tsk_" + "0" * 26,
            "project_id": "prj_" + "0" * 26,
            "goal": "old task",
            "role": "researcher",
            "status": "queued",
            "correlation_id": "cor_" + "0" * 26,
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
    }
    migrated = migrate_event_payload("task.created", legacy, 0, 1)
    assert migrated["task"]["agent_role"] == "researcher"
    assert migrated["task"]["tainted"] is False
    assert Task.model_validate(migrated["task"]).agent_role == "researcher"


def test_missing_migration_path_is_an_error() -> None:
    with pytest.raises(UnsupportedSchemaVersion):
        migrate_event_payload("task.transitioned", {}, 0, 1)
    with pytest.raises(UnsupportedSchemaVersion):
        migrate_event_payload("task.created", {}, 1, 0)


def test_legacy_action_payload_is_migrated_forward() -> None:
    migrated = migrate_event_payload(
        "action.completed", {"call_id": "tc_1", "status": "ok"}, 0, 1
    )
    assert migrated["action_id"] == "tc_1"
    assert migrated["side_effect_committed"] is True
