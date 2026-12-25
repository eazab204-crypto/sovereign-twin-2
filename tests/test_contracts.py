"""Unit tests for the core contracts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from st.contracts.action import ActionReceipt, ActionRequest, ExecutionResult
from st.contracts.approval import ApprovalDecision, ApprovalRequest, validate_decision
from st.contracts.context import CorrelationIds, ExecutionContext
from st.contracts.enums import (
    ActionStatus,
    ActorKind,
    ApprovalStatus,
    ProvenanceKind,
    RiskClass,
    SideEffectClass,
    TaskStatus,
    TrustLevel,
)
from st.contracts.failure import FailureInfo, RecoveryStatus
from st.contracts.identity import ActorIdentity, AgentIdentity, ToolIdentity
from st.contracts.provenance import Provenance
from st.contracts.task import ALLOWED_TRANSITIONS, Task, TaskConstraints, ensure_transition
from st.errors import ApprovalInvalid, InvalidTransition
from st.ids import new_id

NOW = datetime(2026, 5, 1, 9, 30, tzinfo=timezone.utc)


def make_task(**overrides) -> Task:
    fields = dict(
        task_id=new_id("tsk"),
        project_id=new_id("prj"),
        goal="do the thing",
        agent_role="worker",
        correlation_id=new_id("cor"),
        created_at=NOW,
        updated_at=NOW,
    )
    fields.update(overrides)
    return Task(**fields)


def make_request(**overrides) -> ActionRequest:
    fields = dict(
        action_id=new_id("act"),
        project_id=new_id("prj"),
        task_id=new_id("tsk"),
        tool=ToolIdentity(
            name="demo.echo", schema_digest="sha256:" + "a" * 64, risk=RiskClass.LOW
        ),
        arguments={"text": "hello"},
        risk=RiskClass.LOW,
        side_effect=SideEffectClass.NONE,
        logical_operation_id=new_id("op"),
        idempotency_key="sha256:" + "b" * 64,
        correlation_id=new_id("cor"),
        requested_at=NOW,
        requested_by=ActorIdentity.owner(),
    )
    fields.update(overrides)
    return ActionRequest(**fields)


def make_approval_request(request: ActionRequest, **overrides) -> ApprovalRequest:
    fields = dict(
        approval_id=new_id("apr"),
        project_id=request.project_id,
        task_id=request.task_id,
        action_id=request.action_id,
        action_digest=request.action_digest(),
        risk=request.risk,
        reason="sending money needs a human",
        requested_at=NOW,
    )
    fields.update(overrides)
    return ApprovalRequest(**fields)


# --- identifiers -------------------------------------------------------------


def test_identifier_prefixes_are_enforced() -> None:
    with pytest.raises(ValidationError):
        make_task(task_id=new_id("prj"))
    with pytest.raises(ValidationError):
        make_task(task_id="tsk_not-a-ulid")


def test_identifiers_are_unique_and_sortable() -> None:
    ids = [new_id("evt") for _ in range(200)]
    assert len(set(ids)) == 200
    assert all(len(value) == 30 for value in ids)
    assert sorted(ids) == ids  # ULIDs are time-ordered


# --- model behaviour ---------------------------------------------------------


def test_contracts_are_frozen() -> None:
    task = make_task()
    with pytest.raises(ValidationError):
        task.goal = "changed"  # type: ignore[misc]


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make_task(unexpected="value")
    with pytest.raises(ValidationError):
        make_request(approved=True)  # a model cannot smuggle its own approval


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make_task(created_at=datetime(2026, 5, 1, 9, 30))


def test_goal_cannot_be_empty() -> None:
    with pytest.raises(ValidationError):
        make_task(goal="")


def test_serialisation_round_trip_is_stable() -> None:
    task = make_task()
    again = Task.model_validate(task.to_json_dict())
    assert again.to_canonical_json() == task.to_canonical_json()


# --- lifecycle ---------------------------------------------------------------


def test_every_status_has_a_transition_table() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(TaskStatus)


def test_valid_transition_passes_and_invalid_is_refused() -> None:
    ensure_transition(TaskStatus.QUEUED, TaskStatus.RUNNING)
    with pytest.raises(InvalidTransition) as excinfo:
        ensure_transition(TaskStatus.DONE, TaskStatus.RUNNING)
    assert excinfo.value.detail["current"] == "done"
    with pytest.raises(InvalidTransition):
        ensure_transition(TaskStatus.QUEUED, TaskStatus.DONE)


def test_terminal_states_have_no_outgoing_transitions() -> None:
    for terminal in (TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.CANCELLED):
        assert ALLOWED_TRANSITIONS[terminal] == frozenset()
        assert make_task(status=terminal).is_terminal


def test_taint_flag_must_match_sources() -> None:
    with pytest.raises(ValidationError):
        make_task(tainted=True)
    tainted = make_task(tainted=True, taint_sources=(ProvenanceKind.BROWSER_CONTENT,))
    assert tainted.tainted


def test_task_tool_allowlist() -> None:
    restricted = make_task(constraints=TaskConstraints(allowed_tools=("demo.echo",)))
    assert restricted.tool_allowed("demo.echo")
    assert not restricted.tool_allowed("demo.transfer")
    assert make_task().tool_allowed("anything")


# --- identity and provenance -------------------------------------------------


def test_actor_helpers() -> None:
    assert ActorIdentity.owner().kind is ActorKind.OWNER
    assert ActorIdentity.kernel("policy").identifier == "kernel:policy"
    assert ActorIdentity.agent("researcher").kind is ActorKind.AGENT


def test_agent_identity_carries_a_typed_id() -> None:
    agent = AgentIdentity(agent_id=new_id("agt"), role="researcher")
    assert agent.as_actor().identifier == "agent:researcher"
    with pytest.raises(ValidationError):
        AgentIdentity(agent_id=new_id("tsk"), role="researcher")


def test_tool_identity_requires_a_real_digest() -> None:
    with pytest.raises(ValidationError):
        ToolIdentity(name="demo.echo", schema_digest="not-a-hash")


def test_provenance_defaults_by_origin() -> None:
    assert (
        Provenance(kind=ProvenanceKind.BROWSER_CONTENT).effective_trust() is TrustLevel.UNTRUSTED
    )
    assert (
        Provenance(kind=ProvenanceKind.OWNER_INSTRUCTION).effective_trust() is TrustLevel.TRUSTED
    )
    assert Provenance(kind=ProvenanceKind.MCP_RESPONSE).is_untrusted()


def test_execution_context_reports_taint() -> None:
    context = ExecutionContext(
        project_id=new_id("prj"),
        task_id=new_id("tsk"),
        agent=AgentIdentity(agent_id=new_id("agt"), role="worker"),
        owner=ActorIdentity.owner(),
        correlation=CorrelationIds(correlation_id=new_id("cor")),
        taint=(Provenance(kind=ProvenanceKind.FILE_DOCUMENT),),
    )
    assert context.has_untrusted_input()
    assert context.taint_kinds() == ("file_document",)


# --- action, result, receipt -------------------------------------------------


def test_action_digest_is_stable_and_sensitive() -> None:
    request = make_request()
    assert request.action_digest() == make_request(
        action_id=request.action_id,
        project_id=request.project_id,
        task_id=request.task_id,
        tool=request.tool,
        arguments=request.arguments,
        logical_operation_id=request.logical_operation_id,
    ).action_digest()
    changed = make_request(
        project_id=request.project_id,
        task_id=request.task_id,
        tool=request.tool,
        arguments={"text": "different"},
    )
    assert changed.action_digest() != request.action_digest()


def test_execution_result_status_must_match_error_body() -> None:
    with pytest.raises(ValidationError):
        ExecutionResult(status=ActionStatus.ERROR)
    with pytest.raises(ValidationError):
        ExecutionResult(
            status=ActionStatus.OK, error=FailureInfo.permanent("x.y", "boom")
        )


def test_receipt_rejects_inconsistent_bodies() -> None:
    request = make_request()
    common = dict(
        receipt_id=new_id("rcp"),
        action_id=request.action_id,
        project_id=request.project_id,
        task_id=request.task_id,
        attempt_id=new_id("att"),
        idempotency_key=request.idempotency_key,
        event_hash="sha256:" + "c" * 64,
        started_at=NOW,
        finished_at=NOW,
    )
    receipt = ActionReceipt(status=ActionStatus.OK, output={"ok": True}, **common)
    assert receipt.output == {"ok": True}
    with pytest.raises(ValidationError):
        ActionReceipt(status=ActionStatus.ERROR, **common)
    with pytest.raises(ValidationError):
        ActionReceipt(
            status=ActionStatus.OK,
            started_at=NOW,
            finished_at=NOW - timedelta(seconds=1),
            **{k: v for k, v in common.items() if k not in {"started_at", "finished_at"}},
        )


# --- approvals ---------------------------------------------------------------


def test_only_the_owner_can_decide() -> None:
    request = make_approval_request(make_request())
    with pytest.raises(ValidationError):
        ApprovalDecision(
            approval_id=request.approval_id,
            decision=ApprovalStatus.APPROVED,
            action_digest=request.action_digest,
            decided_by=ActorIdentity.agent("worker"),
            decided_at=NOW,
        )


def test_valid_decision_authorises_its_own_action_only() -> None:
    request = make_approval_request(make_request())
    decision = ApprovalDecision(
        approval_id=request.approval_id,
        decision=ApprovalStatus.APPROVED,
        action_digest=request.action_digest,
        decided_by=ActorIdentity.owner(),
        decided_at=NOW,
    )
    assert validate_decision(request, decision, at=NOW) is decision

    other = make_approval_request(make_request(arguments={"text": "other"}))
    with pytest.raises(ApprovalInvalid):
        validate_decision(request, decision.model_copy(update={"action_digest": other.action_digest}))


def test_expired_approval_is_refused() -> None:
    request = make_approval_request(make_request(), expires_at=NOW + timedelta(minutes=5))
    decision = ApprovalDecision(
        approval_id=request.approval_id,
        decision=ApprovalStatus.APPROVED,
        action_digest=request.action_digest,
        decided_by=ActorIdentity.owner(),
        decided_at=NOW,
    )
    with pytest.raises(ApprovalInvalid):
        validate_decision(request, decision, at=NOW + timedelta(minutes=10))


def test_denied_decision_is_not_an_approval() -> None:
    request = make_approval_request(make_request())
    decision = ApprovalDecision(
        approval_id=request.approval_id,
        decision=ApprovalStatus.DENIED,
        action_digest=request.action_digest,
        decided_by=ActorIdentity.owner(),
        decided_at=NOW,
    )
    with pytest.raises(ApprovalInvalid):
        validate_decision(request, decision, at=NOW)


# --- recovery state ----------------------------------------------------------


def test_recovery_state_blocks_retry_when_unresolved() -> None:
    blocked = RecoveryStatus(
        state="requires_manual_review", reason="cannot tell", updated_at=NOW
    )
    assert blocked.blocks_retry
    clear = RecoveryStatus(state="not_required", updated_at=NOW)
    assert not clear.blocks_retry
