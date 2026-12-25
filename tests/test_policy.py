from __future__ import annotations

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.policy.engine import PolicyEngine
from sovereign_twin.policy.registry import Risk, SideEffect, ToolRegistry, ToolSpec


def _spec(**kwargs):
    base = dict(name="demo.tool", description="d", input_schema={"type": "object", "properties": {}},
                risk=Risk.LOW, side_effect=SideEffect.READ)
    base.update(kwargs)
    return ToolSpec(**base)


def test_unregistered_tool_is_denied(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    with pytest.raises(PolicyDenied) as excinfo:
        runtime.policy.evaluate(task=task, tool_name="does.not.exist", arguments={})
    assert "not registered" in excinfo.value.reason


def test_arguments_are_validated_against_the_schema(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    with pytest.raises(PolicyDenied) as excinfo:
        runtime.policy.evaluate(task=task, tool_name="artifact.write_text",
                                arguments={"name": "x"})  # missing "text"
    assert "validation" in excinfo.value.reason
    assert excinfo.value.detail["errors"]


def test_tainted_task_escalates_a_write_to_approval(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    clean = runtime.policy.evaluate(task=task, tool_name="artifact.write_text",
                                    arguments={"name": "a.txt", "text": "x"})
    assert clean.requires_approval is False
    runtime.tasks.taint(task.task_id, "tool:browser.extract")
    tainted = runtime.policy.evaluate(task=runtime.tasks.get(task.task_id),
                                      tool_name="artifact.write_text",
                                      arguments={"name": "a.txt", "text": "x"})
    assert tainted.requires_approval is True
    assert tainted.risk is Risk.HIGH


def test_high_risk_always_needs_approval(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    decision = runtime.policy.evaluate(task=task, tool_name="software.openhands_task",
                                       arguments={"instruction": "do something bounded"})
    assert decision.requires_approval is True


def test_approvals_disabled_fails_closed():
    registry = ToolRegistry()
    registry.register(_spec(name="risky", risk=Risk.CRITICAL, handler=lambda c, a: {}))
    engine = PolicyEngine(registry, approvals_enabled=False)

    class FakeTask:
        task_id = "tsk_1"
        status = "running"
        tainted = False
        taint_source = None
        state: dict = {}

        @property
        def terminal(self):
            return False

    with pytest.raises(PolicyDenied) as excinfo:
        engine.evaluate(task=FakeTask(), tool_name="risky", arguments={})
    assert "approvals are disabled" in excinfo.value.reason


def test_allowed_tool_set_is_enforced(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g",
                                state={"allowed_tools": ["artifact.write_text"]})
    with pytest.raises(PolicyDenied):
        runtime.policy.evaluate(task=task, tool_name="model.complete", arguments={"prompt": "hi"})


def test_terminal_task_denies_further_actions(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="g")
    runtime.tasks.transition(task.task_id, "running", "start")
    runtime.tasks.transition(task.task_id, "done", "finish")
    with pytest.raises(PolicyDenied):
        runtime.policy.evaluate(task=runtime.tasks.get(task.task_id),
                                tool_name="artifact.write_text",
                                arguments={"name": "a.txt", "text": "x"})


def test_schema_must_be_an_object():
    registry = ToolRegistry()
    with pytest.raises(Exception):
        registry.register(_spec(name="bad", input_schema={"type": "string"}))
