from __future__ import annotations

import pytest

from sovereign_twin.errors import ApprovalInvalid


def _request(runtime, task):
    return runtime.approvals.request(
        task_id=task.task_id, tool_name="software.openhands_task",
        arguments={"instruction": "bounded task"}, spec=runtime.registry.require("software.openhands_task"),
        risk="high", summary="test approval",
    )


def test_approval_is_bound_to_the_action_digest(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    approval = _request(runtime, task)
    runtime.approvals.decide(approval.approval_id, approved=True, decided_by="owner")
    runtime.approvals.validate(approval.approval_id, tool_name="software.openhands_task",
                               arguments={"instruction": "bounded task"}, task_id=task.task_id)
    with pytest.raises(ApprovalInvalid):
        runtime.approvals.validate(approval.approval_id, tool_name="software.openhands_task",
                                   arguments={"instruction": "a different task"}, task_id=task.task_id)


def test_approval_is_single_use(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    approval = _request(runtime, task)
    runtime.approvals.decide(approval.approval_id, approved=True, decided_by="owner")
    runtime.approvals.consume(approval.approval_id)
    with pytest.raises(ApprovalInvalid) as excinfo:
        runtime.approvals.validate(approval.approval_id, tool_name="software.openhands_task",
                                   arguments={"instruction": "bounded task"}, task_id=task.task_id)
    assert "already used" in str(excinfo.value)


def test_the_system_cannot_approve_itself(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    approval = _request(runtime, task)
    for identity in ("agent", "kernel", "system", "model", "  "):
        with pytest.raises(ApprovalInvalid):
            runtime.approvals.decide(approval.approval_id, approved=True, decided_by=identity)


def test_denied_approval_cannot_be_used(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    approval = _request(runtime, task)
    runtime.approvals.decide(approval.approval_id, approved=False, decided_by="owner", note="no")
    with pytest.raises(ApprovalInvalid):
        runtime.approvals.validate(approval.approval_id, tool_name="software.openhands_task",
                                   arguments={"instruction": "bounded task"}, task_id=task.task_id)


def test_expired_approval_is_marked(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    approval = _request(runtime, task)
    runtime.db.execute("UPDATE approvals SET requested_at = '2020-01-01T00:00:00.000000Z' WHERE approval_id = ?",
                       (approval.approval_id,))
    expired = runtime.approvals.expire_stale()
    assert approval.approval_id in expired
    assert runtime.approvals.get(approval.approval_id).status == "expired"
