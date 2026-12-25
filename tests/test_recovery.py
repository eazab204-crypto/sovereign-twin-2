from __future__ import annotations

import json

import pytest

from sovereign_twin.execution.operations import default_key


def _interrupted_operation(runtime, project, value="recover-me"):
    task = runtime.tasks.create(project_id=project["project_id"], goal="effect")
    runtime.tasks.transition(task.task_id, "running", "start")
    decision = runtime.policy.evaluate(task=runtime.tasks.get(task.task_id),
                                       tool_name="demo.record_effect", arguments={"value": value})
    key = default_key(task.task_id, "demo.record_effect", {"value": value})
    operation = runtime.operations.plan(task_id=task.task_id, tool_name="demo.record_effect",
                                        arguments={"value": value}, action_digest=decision.digest,
                                        idempotency_key=key)
    attempt = runtime.operations.begin_attempt(operation.operation_id)
    from sovereign_twin.context import ExecutionContext
    spec = runtime.registry.require("demo.record_effect")
    context = ExecutionContext(task=task, artifact_store=runtime.artifacts, operation_id=operation.operation_id)
    spec.handler(context, {"value": value})   # effect happens
    return task, operation, key                # ...and nothing records the outcome


def test_scan_marks_uncertain_and_requires_evidence(runtime, project):
    task, operation, key = _interrupted_operation(runtime, project)
    records = runtime.recovery.scan()
    assert len(records) == 1
    assert records[0].operation_id == operation.operation_id
    assert runtime.operations.get(operation.operation_id).state == "uncertain"
    assert any(e.type == "recovery.required" for e in runtime.ledger.events(task_id=task.task_id))


def test_resolution_needs_evidence(runtime, project):
    _, operation, _ = _interrupted_operation(runtime, project)
    record = runtime.recovery.scan()[0]
    try:
        runtime.recovery.resolve(record.recovery_id, resolution="confirmed_applied",
                                 evidence="  ", resolved_by="owner")
    except Exception as exc:
        assert "evidence" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("resolution without evidence must be refused")


def test_confirmed_applied_commits_and_replay_does_not_duplicate(runtime, project):
    task, operation, key = _interrupted_operation(runtime, project, value="once-only")
    record = runtime.recovery.scan()[0]
    runtime.recovery.resolve(record.recovery_id, resolution="confirmed_applied",
                             evidence="the effect is visible in effects.log exactly once", resolved_by="owner")
    assert runtime.operations.get(operation.operation_id).state == "committed"
    result = runtime.executor.execute(runtime.tasks.get(task.task_id), "demo.record_effect",
                                      {"value": "once-only"}, idempotency_key=key)
    assert result.cached is True
    lines = [json.loads(line) for line in
             (runtime.settings.data_dir / "effects.log").read_text().splitlines() if line.strip()]
    assert sum(1 for line in lines if line["value"] == "once-only") == 1


def test_confirmed_not_applied_allows_a_retry(runtime, project):
    task, operation, key = _interrupted_operation(runtime, project, value="retry-me")
    (runtime.settings.data_dir / "effects.log").unlink()
    record = runtime.recovery.scan()[0]
    runtime.recovery.resolve(record.recovery_id, resolution="confirmed_not_applied",
                             evidence="the effect file does not exist, so nothing was written",
                             resolved_by="owner")
    assert runtime.operations.get(operation.operation_id).state == "failed"
    # A retry of an irreversible action is a new execution and needs a new
    # owner approval; recovery does not hand out authority.
    from sovereign_twin.errors import ApprovalRequired

    runtime.tasks.transition(task.task_id, "running", "retry")
    with pytest.raises(ApprovalRequired) as excinfo:
        runtime.executor.execute(runtime.tasks.get(task.task_id), "demo.record_effect",
                                 {"value": "retry-me"}, idempotency_key=key)
    runtime.approvals.decide(excinfo.value.approval_id, approved=True, decided_by="owner")
    result = runtime.executor.execute(runtime.tasks.get(task.task_id), "demo.record_effect",
                                      {"value": "retry-me"}, idempotency_key=key,
                                      approval_id=excinfo.value.approval_id)
    assert result.cached is False
    assert result.operation.attempt_count == 2


def test_planned_but_never_attempted_is_not_a_recovery_case(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    decision = runtime.policy.evaluate(task=task, tool_name="demo.record_effect", arguments={"value": "x"})
    runtime.operations.plan(task_id=task.task_id, tool_name="demo.record_effect", arguments={"value": "x"},
                            action_digest=decision.digest, idempotency_key="k-never-run")
    assert runtime.recovery.scan() == []
