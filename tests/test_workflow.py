"""Workflow tests against the real LangGraph engine.

The provider is scripted because the model is not what is under test here; the
graph, the checkpoint store, the interrupt and the resume are.
"""

from __future__ import annotations

import json

from sovereign_twin.workflow.graph import SovereignWorkflow


def test_workflow_plans_executes_and_verifies(runtime, project, scripted_gateway):
    task = runtime.tasks.create(project_id=project["project_id"], goal="write a file")
    result = runtime.workflow.start(task.task_id)
    assert result.values["plan_source"] == "model"
    assert result.status == "done"
    report = result.values["report"]
    assert report["steps_executed"] == 1
    assert report["verified"] is True
    assert scripted_gateway.providers["scripted"].calls == 1


def test_unregistered_tool_in_a_model_plan_is_refused(runtime, project):
    from sovereign_twin.providers.gateway import ModelGateway
    from tests.conftest import ScriptedProvider

    plan = {"steps": [{"tool": "not.a.tool", "arguments": {}, "why": "x"}]}
    runtime.nodes.gateway = ModelGateway({"scripted": ScriptedProvider(json.dumps(plan))}, ("scripted",))
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    result = runtime.workflow.start(task.task_id)
    # The model plan was rejected; the built-in fallback planned instead.
    assert result.values["plan_source"] == "builtin_fallback"


def test_approval_interrupt_and_resume(runtime, project, scripted_gateway):
    runtime.nodes.gateway = None
    plan = [{"tool": "demo.record_effect", "arguments": {"value": "approved-effect"},
             "why": "irreversible"}]
    task = runtime.tasks.create(project_id=project["project_id"], goal="effect")
    result = runtime.workflow.start(task.task_id, plan_hint=plan)
    assert result.interrupted is True
    assert result.interrupt_payload["tool"] == "demo.record_effect"
    assert runtime.tasks.get(task.task_id).status == "waiting_approval"

    resumed = runtime.workflow.resume(task.task_id, {"approved": True, "decided_by": "owner"})
    assert resumed.status == "done"
    assert runtime.tasks.get(task.task_id).status == "done"
    assert runtime.approvals.get(result.interrupt_payload["approval_id"]).status == "approved"


def test_denied_approval_stops_the_step(runtime, project, scripted_gateway):
    runtime.nodes.gateway = None
    plan = [{"tool": "demo.record_effect", "arguments": {"value": "denied-effect"}, "why": "irreversible"}]
    task = runtime.tasks.create(project_id=project["project_id"], goal="effect")
    result = runtime.workflow.start(task.task_id, plan_hint=plan)
    assert result.interrupted
    resumed = runtime.workflow.resume(task.task_id, {"approved": False, "decided_by": "owner", "note": "no"})
    assert resumed.status == "failed"
    assert not (runtime.settings.data_dir / "effects.log").exists()


def test_workflow_resumes_in_a_new_process_boundary(runtime, settings, project, scripted_gateway):
    """A second workflow object on the same checkpoint file continues the run."""
    runtime.nodes.gateway = None
    plan = [{"tool": "demo.record_effect", "arguments": {"value": "restart-effect"}, "why": "irreversible"}]
    task = runtime.tasks.create(project_id=project["project_id"], goal="effect")
    result = runtime.workflow.start(task.task_id, plan_hint=plan)
    assert result.interrupted

    from sovereign_twin.app import build_runtime

    second = build_runtime(settings, start_mcp=False)
    try:
        snapshot = second.workflow.snapshot(task.task_id)
        assert "approval_gate" in snapshot["next"]
        resumed = second.workflow.resume(task.task_id, {"approved": True, "decided_by": "owner"})
        assert resumed.status == "done"
    finally:
        second.close()


def test_checkpoint_is_not_the_ledger(runtime, project, scripted_gateway):
    task = runtime.tasks.create(project_id=project["project_id"], goal="write")
    runtime.workflow.start(task.task_id)
    checkpoint_tables = {row["name"] for row in runtime.db.query(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "checkpoints" not in checkpoint_tables
    assert runtime.settings.checkpoint_path.exists()
