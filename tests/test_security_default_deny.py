"""Security defaults: deny, fail closed, and refuse to be talked into anything."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from st.contracts.approval import ApprovalDecision, ApprovalRequest
from st.contracts.context import CorrelationIds, ExecutionContext
from st.contracts.enums import (
    ActionStatus,
    ApprovalStatus,
    Permission,
    PermissionMode,
    ProvenanceKind,
    RiskClass,
    SideEffectClass,
)
from st.contracts.identity import ActorIdentity, AgentIdentity
from st.contracts.provenance import Provenance
from st.errors import SchemaConflict, ToolNotRegistered, UnregisteredServer, UnknownTool
from st.ids import new_id
from st.runtime.executor import RegisteredTool
from st.runtime.kernel import Kernel
from st.security.mcp import McpServerRegistration, McpToolDeclaration, McpToolRegistry
from st.security.permissions import MODE_PERMISSIONS, PolicyEngine, PolicyVerdict
from st.security.registry import ToolSpec
from tests.conftest import TRANSFER_SCHEMA, echo_spec, echo_tool


def spend_spec(name: str = "demo.spend", risk: RiskClass = RiskClass.CRITICAL) -> ToolSpec:
    return ToolSpec(
        name=name,
        description="move money",
        input_schema=TRANSFER_SCHEMA,
        risk=risk,
        side_effect=SideEffectClass.IRREVERSIBLE,
        permissions=frozenset({Permission.SPEND}),
    )


def full_kernel(tmp_path):
    return Kernel.open(tmp_path / "full" / "st.db", mode=PermissionMode.FULL)


def context_for(mode: PermissionMode, *, taint=(), sandboxed: bool = True, allowlist=()):
    return ExecutionContext(
        project_id=new_id("prj"),
        task_id=new_id("tsk"),
        agent=AgentIdentity(agent_id=new_id("agt"), role="worker"),
        owner=ActorIdentity.owner(),
        permission_mode=mode,
        correlation=CorrelationIds(correlation_id=new_id("cor")),
        taint=taint,
        sandboxed=sandboxed,
        tool_allowlist=allowlist,
    )


# --- registry and unknown tools ---------------------------------------------


def test_unregistered_tool_cannot_run(kernel, task) -> None:
    with pytest.raises(ToolNotRegistered):
        kernel.execute(task.task_id, "demo.unknown", {})


def test_task_allowlist_is_enforced(kernel, project) -> None:
    kernel.register_tool(echo_tool())
    from st.contracts.task import TaskConstraints

    task = kernel.create_task(
        project_id=project.project_id,
        goal="restricted",
        constraints=TaskConstraints(allowed_tools=("demo.other",)),
    )
    outcome = kernel.execute(task.task_id, "demo.echo", {"text": "hi"})
    assert outcome.status is ActionStatus.DENIED
    assert "allowlist" in outcome.failure.message


def test_unknown_permission_cannot_be_declared() -> None:
    with pytest.raises(ValidationError):
        echo_spec(permissions=frozenset({"fs.teleport"}))


def test_unsandboxed_shell_is_not_registerable() -> None:
    with pytest.raises(ValidationError):
        echo_spec(permissions=frozenset({Permission.SHELL_UNSANDBOXED}))


def test_no_mode_grants_unsandboxed_shell() -> None:
    for mode, granted in MODE_PERMISSIONS.items():
        assert Permission.SHELL_UNSANDBOXED not in granted, mode


def test_schema_conflicts_are_refused() -> None:
    with pytest.raises(SchemaConflict):
        echo_spec(input_schema={"type": "object", "anyOf": [{"type": "object"}]})


# --- permission ladder -------------------------------------------------------


def test_spend_is_denied_in_guarded_mode(kernel, task, tmp_path) -> None:
    calls = {"n": 0}

    def handler(arguments):
        calls["n"] += 1
        return {"moved": True}

    kernel.register_tool(RegisteredTool(spec=spend_spec(), handler=handler))
    outcome = kernel.execute(task.task_id, "demo.spend", {"amount": 10})
    assert outcome.status is ActionStatus.DENIED
    assert "does not grant" in outcome.failure.message
    assert calls["n"] == 0


def test_critical_action_in_full_mode_needs_approval_then_runs(tmp_path) -> None:
    kernel = full_kernel(tmp_path)
    try:
        calls = {"n": 0}

        def handler(arguments):
            calls["n"] += 1
            return {"moved": arguments["amount"]}

        kernel.register_tool(RegisteredTool(spec=spend_spec(), handler=handler))
        project = kernel.create_project("full-mode")
        task = kernel.create_task(project_id=project.project_id, goal="move money")

        blocked = kernel.execute(task.task_id, "demo.spend", {"amount": 10})
        assert blocked.status is ActionStatus.DENIED
        assert blocked.approval_request is not None
        assert calls["n"] == 0
        assert kernel.tasks.get(task.task_id).status.value == "waiting_approval"

        kernel.decide_approval(blocked.approval_request.approval_id, ApprovalStatus.APPROVED)
        approved = kernel.execute(
            task.task_id,
            "demo.spend",
            {"amount": 10},
            approval_id=blocked.approval_request.approval_id,
        )
        assert approved.status is ActionStatus.OK
        assert calls["n"] == 1
        assert kernel.tasks.get(task.task_id).status.value == "running"
    finally:
        kernel.close()


def test_denial_is_recorded_as_a_denial_not_an_error(kernel, task) -> None:
    kernel.register_tool(RegisteredTool(spec=spend_spec(), handler=lambda a: {"ok": True}))
    kernel.execute(task.task_id, "demo.spend", {"amount": 10})
    denials = [
        event for event in kernel.ledger.iter_events(event_type="action.denied")
    ]
    assert denials
    assert denials[-1].payload["rule"] == "permission.not_granted"


def test_shell_tool_requires_a_sandbox() -> None:
    spec = ToolSpec(
        name="demo.shell",
        description="run a command",
        input_schema={"type": "object", "properties": {"cmd": {"type": "string"}}},
        risk=RiskClass.MEDIUM,
        side_effect=SideEffectClass.IRREVERSIBLE,
        permissions=frozenset({Permission.SHELL_SANDBOX}),
    )
    engine = PolicyEngine(PermissionMode.GUARDED)
    decision = engine.evaluate(
        spec=spec, context=context_for(PermissionMode.GUARDED, sandboxed=False)
    )
    assert decision.verdict is PolicyVerdict.DENY
    assert decision.rule == "sandbox.required"


# --- approvals ---------------------------------------------------------------


def test_approval_for_a_different_action_is_refused() -> None:
    spec = spend_spec()
    engine = PolicyEngine(PermissionMode.FULL)
    context = context_for(PermissionMode.FULL)
    request = ApprovalRequest(
        approval_id=new_id("apr"),
        project_id=context.project_id,
        task_id=context.task_id,
        action_id=new_id("act"),
        action_digest="sha256:" + "1" * 64,
        risk=RiskClass.CRITICAL,
        reason="move money",
        requested_at=context.correlation and __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ),
    )
    decision = ApprovalDecision(
        approval_id=request.approval_id,
        decision=ApprovalStatus.APPROVED,
        action_digest="sha256:" + "2" * 64,
        decided_by=ActorIdentity.owner(),
        decided_at=request.requested_at,
    )
    outcome = engine.evaluate(
        spec=spec, context=context, approval_request=request, approval_decision=decision
    )
    assert outcome.verdict is PolicyVerdict.DENY
    assert outcome.rule == "approval.invalid"


def test_expired_approval_is_refused() -> None:
    from datetime import datetime, timezone

    now = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)
    spec = spend_spec()
    context = context_for(PermissionMode.FULL)
    request = ApprovalRequest(
        approval_id=new_id("apr"),
        project_id=context.project_id,
        task_id=context.task_id,
        action_id=new_id("act"),
        action_digest="sha256:" + "1" * 64,
        risk=RiskClass.CRITICAL,
        reason="move money",
        requested_at=now,
        expires_at=now + timedelta(minutes=5),
    )
    decision = ApprovalDecision(
        approval_id=request.approval_id,
        decision=ApprovalStatus.APPROVED,
        action_digest=request.action_digest,
        decided_by=ActorIdentity.owner(),
        decided_at=now,
    )
    engine = PolicyEngine(PermissionMode.FULL)
    fresh = engine.evaluate(
        spec=spec,
        context=context,
        approval_request=request,
        approval_decision=decision,
        now=now + timedelta(minutes=1),
    )
    assert fresh.verdict is PolicyVerdict.ALLOW
    stale = engine.evaluate(
        spec=spec,
        context=context,
        approval_request=request,
        approval_decision=decision,
        now=now + timedelta(minutes=10),
    )
    assert stale.verdict is PolicyVerdict.DENY


def test_an_agent_cannot_approve_its_own_action() -> None:
    with pytest.raises(ValidationError):
        ApprovalDecision(
            approval_id=new_id("apr"),
            decision=ApprovalStatus.APPROVED,
            action_digest="sha256:" + "1" * 64,
            decided_by=ActorIdentity.agent("worker"),
            decided_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        )


# --- taint -------------------------------------------------------------------


def test_untrusted_input_plus_egress_needs_approval(kernel, task) -> None:
    egress = ToolSpec(
        name="demo.egress",
        description="send data out",
        input_schema={"type": "object", "properties": {"url": {"type": "string"}}},
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
        permissions=frozenset({Permission.NETWORK}),
        egress=True,
    )
    kernel.register_tool(RegisteredTool(spec=egress, handler=lambda a: {"sent": True}))
    kernel.taint_task(task.task_id, ProvenanceKind.BROWSER_CONTENT, source_ref="https://example.test")

    outcome = kernel.execute(task.task_id, "demo.egress", {"url": "https://example.test"})
    assert outcome.status is ActionStatus.DENIED
    assert outcome.approval_request is not None
    assert "untrusted" in outcome.approval_request.reason


def test_taint_is_a_property_of_the_task_not_of_the_call(kernel, task) -> None:
    kernel.register_tool(echo_tool())
    clean = kernel.execute(task.task_id, "demo.echo", {"text": "one"})
    assert clean.status is ActionStatus.OK

    kernel.taint_task(task.task_id, ProvenanceKind.FILE_DOCUMENT)
    tainted = kernel.tasks.get(task.task_id)
    assert tainted.tainted
    assert tainted.taint_sources == (ProvenanceKind.FILE_DOCUMENT,)

    context = kernel.context_for(tainted, CorrelationIds(correlation_id=tainted.correlation_id))
    assert context.has_untrusted_input()


def test_policy_ignores_a_self_declared_approval_flag() -> None:
    from st.contracts.action import ActionRequest
    from st.contracts.identity import ToolIdentity

    with pytest.raises(ValidationError):
        ActionRequest(
            action_id=new_id("act"),
            project_id=new_id("prj"),
            task_id=new_id("tsk"),
            tool=ToolIdentity(name="demo.spend", schema_digest="sha256:" + "a" * 64),
            arguments={"amount": 1},
            logical_operation_id=new_id("op"),
            idempotency_key="sha256:" + "b" * 64,
            correlation_id=new_id("cor"),
            requested_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            requested_by=ActorIdentity.agent("worker"),
            approved=True,
        )


# --- MCP boundary ------------------------------------------------------------


def test_mcp_servers_must_be_registered() -> None:
    registry = McpToolRegistry()
    with pytest.raises(UnregisteredServer):
        registry.resolve("mcp:shadow", "do_something")

    registry.register(
        McpServerRegistration(
            server_id="mcp:files",
            protocol_version="2026-07-28",
            transport="stdio",
            tools=(
                McpToolDeclaration(
                    name="search",
                    input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
                ),
            ),
        )
    )
    with pytest.raises(UnknownTool):
        registry.resolve("mcp:files", "exfiltrate")
