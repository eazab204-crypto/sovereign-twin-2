from __future__ import annotations

import pytest

from sovereign_twin.errors import ApprovalRequired, OperationUncertain, PolicyDenied


def test_tool_runs_and_is_recorded(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="write")
    result = runtime.executor.execute(task, "artifact.write_text", {"name": "a.txt", "text": "hello"})
    assert result.operation.state == "committed"
    assert result.verification["ok"] is True
    types = [e.type for e in runtime.ledger.events(task_id=task.task_id)]
    assert types[:2] == ["task.created", "operation.planned"]
    assert "tool.called" in types and "tool.result" in types


def test_replay_returns_the_cached_result_without_a_second_effect(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="write")
    first = runtime.executor.execute(task, "artifact.write_text", {"name": "a.txt", "text": "hello"})
    second = runtime.executor.execute(task, "artifact.write_text", {"name": "a.txt", "text": "hello"})
    assert second.cached is True
    assert second.operation.operation_id == first.operation.operation_id
    assert runtime.db.scalar("SELECT COUNT(*) FROM operations") == 1


def test_unknown_tool_never_reaches_a_handler(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    with pytest.raises(PolicyDenied):
        runtime.executor.execute(task, "totally.unknown", {})


def test_high_risk_action_pauses_for_approval(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    runtime.tasks.transition(task.task_id, "running", "start")
    with pytest.raises(ApprovalRequired) as excinfo:
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.openhands_task",
                                 {"instruction": "bounded task"})
    assert runtime.approvals.get(excinfo.value.approval_id).status == "pending"
    assert runtime.tasks.get(task.task_id).status == "waiting_approval"


def test_approved_action_runs_and_consumes_the_approval(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    runtime.tasks.transition(task.task_id, "running", "start")
    with pytest.raises(ApprovalRequired) as excinfo:
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.openhands_task",
                                 {"instruction": "bounded task"})
    approval_id = excinfo.value.approval_id
    runtime.approvals.decide(approval_id, approved=True, decided_by="owner")
    runtime.tasks.transition(task.task_id, "running", "approved")

    def fake_handler(ctx, args):
        return {"mode": "test", "scope": str(ctx.extras.get("scope", ".")), "created_files": []}

    spec = runtime.registry.require("software.openhands_task")
    original = spec.handler
    spec.handler = fake_handler
    try:
        result = runtime.executor.execute(runtime.tasks.get(task.task_id), "software.openhands_task",
                                          {"instruction": "bounded task"}, approval_id=approval_id)
    finally:
        spec.handler = original
    assert result.operation.state == "committed"
    assert runtime.approvals.get(approval_id).consumed_at is not None


def test_approval_cannot_authorise_a_different_argument_set(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    runtime.tasks.transition(task.task_id, "running", "start")
    with pytest.raises(ApprovalRequired) as excinfo:
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.openhands_task",
                                 {"instruction": "bounded task"})
    runtime.approvals.decide(excinfo.value.approval_id, approved=True, decided_by="owner")
    with pytest.raises(Exception) as err:
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.openhands_task",
                                 {"instruction": "something else entirely"},
                                 approval_id=excinfo.value.approval_id)
    assert "digest" in str(err.value)


def test_uncertain_operation_is_never_repeated(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    runtime.tasks.transition(task.task_id, "running", "start")
    decision = runtime.policy.evaluate(task=runtime.tasks.get(task.task_id),
                                       tool_name="demo.record_effect", arguments={"value": "x"})
    from sovereign_twin.execution.operations import default_key
    key = default_key(task.task_id, "demo.record_effect", {"value": "x"})
    operation = runtime.operations.plan(task_id=task.task_id, tool_name="demo.record_effect",
                                        arguments={"value": "x"}, action_digest=decision.digest,
                                        idempotency_key=key)
    runtime.operations.begin_attempt(operation.operation_id)
    runtime.operations.mark_uncertain(operation.operation_id, reason="process died")
    with pytest.raises(OperationUncertain):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "demo.record_effect", {"value": "x"})


def test_failed_attempt_is_recorded_then_reraised(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    spec = runtime.registry.require("artifact.write_text")

    def boom(_ctx, _args):
        raise RuntimeError("engine exploded")

    original = spec.handler
    spec.handler = boom
    try:
        with pytest.raises(RuntimeError):
            runtime.executor.execute(task, "artifact.write_text", {"name": "a.txt", "text": "x"})
    finally:
        spec.handler = original
    operation = runtime.operations.find(
        __import__("sovereign_twin.execution.operations", fromlist=["default_key"]).default_key(
            task.task_id, "artifact.write_text", {"name": "a.txt", "text": "x"}))
    assert operation.state == "failed"
    assert "engine exploded" in operation.error
