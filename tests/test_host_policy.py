"""T8: the sensitivity classifier, plugged into the existing approval ladder.

The brief's four categories, as observable behaviour:

    A  read-only observation          no approval
    B  reversible interaction         no approval, unless the task is tainted
    C  a sensitive action             approval, bound to the exact steps
    D  process start                  approval, always, and an allowlist

There is no second approval system here: these tests drive the Phase 0
``PolicyEngine`` and ``ApprovalService`` through the host's classifier.
"""

from __future__ import annotations

import pytest

from sovereign_twin.errors import ApprovalInvalid, PolicyDenied
from sovereign_twin.host.config import HostSettings
from sovereign_twin.host.policy import (
    DESTRUCTIVE_ACCELERATORS,
    HostPolicyEngine,
    classify_act,
    install_host_policy,
)
from sovereign_twin.host.windows_tools import ACT, LAUNCH, LIST_WINDOWS, READ_TREE, TOOL_NAMES

#: Real reference shapes: the schema is built from the implementation's own
#: lengths, so a test that invents a shorter ref is testing a refusal, not a call.
WINDOW_REF = "w" + "a" * 10
BUTTON_REF = "r" + "b" * 16


def steps(*items):
    return [dict(item) for item in items]


def act(steps_list, expect=None):
    arguments = {"window_ref": WINDOW_REF, "steps": steps_list}
    if expect:
        arguments["expect"] = expect
    return arguments


@pytest.fixture()
def engine(runtime):
    from sovereign_twin.host.windows_tools import register_windows_tools

    if runtime.host_tools:
        # Windows with the host enabled: build_runtime registered the tools and
        # installed this classifier, so this reuses it instead of registering twice.
        return runtime.policy
    register_windows_tools(runtime.registry, HostSettings(enabled=True), runtime.artifacts)
    return install_host_policy(runtime)


@pytest.fixture()
def task(runtime):
    project = runtime.tasks.create_project("classifier-tests")
    return runtime.tasks.create(project_id=project["project_id"], goal="decide what is sensitive")


# -- the classifier itself ------------------------------------------------

def test_a_plain_click_is_not_sensitive():
    assert classify_act(act(steps({"action": "click", "ref": BUTTON_REF}))).sensitive is False


def test_typing_a_sentence_is_not_sensitive():
    finding = classify_act(act(steps({"action": "type", "ref": BUTTON_REF, "text": "hello there"})))
    assert finding.sensitive is False


@pytest.mark.parametrize("text", [
    "C:\\Windows\\System32\\cmd.exe",
    "/usr/bin/env",
    "https://example.com",
    "powershell -enc AAAA",
    "schtasks /create /tn x",
])
def test_typing_a_path_or_a_command_is_sensitive(text):
    finding = classify_act(act(steps({"action": "type", "ref": BUTTON_REF, "text": text})))
    assert finding.sensitive is True


def test_closing_a_window_is_sensitive():
    assert classify_act(act(steps({"action": "close_window"}))).sensitive is True


@pytest.mark.parametrize("accelerator", sorted(DESTRUCTIVE_ACCELERATORS))
def test_destructive_accelerators_are_sensitive(accelerator):
    keys = accelerator.split("+")
    finding = classify_act(act(steps({"action": "keypress", "ref": BUTTON_REF, "keys": keys})))
    assert finding.sensitive is True


# -- the four categories through the engine -------------------------------

@pytest.mark.parametrize("tool", [LIST_WINDOWS, READ_TREE])
def test_category_a_reads_need_no_approval(engine, task, tool):
    decision = engine.evaluate(task=task, tool_name=tool, arguments={"window_ref": WINDOW_REF}
                              if tool == READ_TREE else {})
    assert decision.requires_approval is False


def test_category_b_a_plain_click_needs_no_approval(engine, task):
    decision = engine.evaluate(task=task, tool_name=ACT,
                              arguments=act(steps({"action": "click", "ref": BUTTON_REF})))
    assert decision.allowed is True
    assert decision.requires_approval is False
    assert decision.risk.value == "medium"


def test_a_tainted_task_escalates_a_plain_click_to_high(engine, task, runtime):
    runtime.tasks.taint(task.task_id, "tool:host.windows_read_tree",
                        note="window text is written by the application")
    tainted = runtime.tasks.get(task.task_id)
    decision = engine.evaluate(task=tainted, tool_name=ACT,
                               arguments=act(steps({"action": "click", "ref": BUTTON_REF})))
    assert decision.requires_approval is True
    assert decision.risk.value == "high"
    assert any("tainted" in reason for reason in decision.reasons)


def test_category_c_closing_a_document_needs_approval(engine, task):
    decision = engine.evaluate(task=task, tool_name=ACT,
                               arguments=act(steps({"action": "close_window"})))
    assert decision.requires_approval is True
    assert decision.risk.value == "high"
    assert any("unsaved" in reason for reason in decision.reasons)


def test_category_c_typing_a_path_needs_approval(engine, task):
    decision = engine.evaluate(
        task=task, tool_name=ACT,
        arguments=act(steps({"action": "type", "ref": BUTTON_REF, "text": "C:\\temp\\a.txt"})))
    assert decision.requires_approval is True


def test_category_d_launch_always_needs_approval(engine, task):
    decision = engine.evaluate(task=task, tool_name=LAUNCH,
                               arguments={"executable": "notepad.exe"})
    assert decision.requires_approval is True
    assert decision.risk.value == "high"


def test_a_sensitive_action_is_refused_when_approvals_are_disabled(runtime, task):
    from sovereign_twin.host.windows_tools import register_windows_tools

    if not runtime.host_tools:
        register_windows_tools(runtime.registry, HostSettings(enabled=True), runtime.artifacts)
    closed = HostPolicyEngine(runtime.registry, approvals_enabled=False)
    with pytest.raises(PolicyDenied):
        closed.evaluate(task=task, tool_name=ACT,
                        arguments=act(steps({"action": "close_window"})))


# -- the approval is bound to the exact steps -----------------------------

def test_the_digest_changes_when_one_character_changes(engine, task):
    first = engine.evaluate(task=task, tool_name=ACT,
                            arguments=act(steps({"action": "type", "ref": BUTTON_REF, "text": "C:\\a"})))
    second = engine.evaluate(task=task, tool_name=ACT,
                             arguments=act(steps({"action": "type", "ref": BUTTON_REF, "text": "C:\\b"})))
    assert first.digest != second.digest


def test_an_approval_for_one_call_cannot_authorise_a_different_one(engine, runtime, task):
    arguments = act(steps({"action": "type", "ref": BUTTON_REF, "text": "C:\\a.txt"}))
    decision = engine.evaluate(task=task, tool_name=ACT, arguments=arguments)
    approval = runtime.approvals.request(
        task_id=task.task_id, tool_name=ACT, arguments=arguments,
        spec=runtime.registry.require(ACT), risk=decision.risk.value,
        summary="close the document window",
    )
    runtime.approvals.decide(approval.approval_id, approved=True, decided_by="owner")

    changed = act(steps({"action": "type", "ref": BUTTON_REF, "text": "C:\\b.txt"}))
    with pytest.raises(ApprovalInvalid):
        runtime.approvals.validate(approval.approval_id, tool_name=ACT, arguments=changed,
                                   task_id=task.task_id)
    # The unchanged call still validates, and consuming it spends it.
    assert runtime.approvals.validate(approval.approval_id, tool_name=ACT, arguments=arguments,
                                      task_id=task.task_id).approval_id == approval.approval_id


def test_a_sensitive_approval_is_single_use(engine, runtime, task):
    arguments = act(steps({"action": "close_window"}))
    decision = engine.evaluate(task=task, tool_name=ACT, arguments=arguments)
    approval = runtime.approvals.request(
        task_id=task.task_id, tool_name=ACT, arguments=arguments,
        spec=runtime.registry.require(ACT), risk=decision.risk.value,
        summary="close the document window",
    )
    runtime.approvals.decide(approval.approval_id, approved=True, decided_by="owner")
    runtime.approvals.consume(approval.approval_id)
    with pytest.raises(ApprovalInvalid):
        runtime.approvals.validate(approval.approval_id, tool_name=ACT, arguments=arguments,
                                   task_id=task.task_id)


def test_every_host_tool_is_covered_by_the_four_categories(engine, task):
    # A and B need no approval, C and D do; nothing is left unclassified.
    reads = [LIST_WINDOWS, READ_TREE]
    for name in reads:
        decision = engine.evaluate(task=task, tool_name=name, arguments={}
                                   if name == LIST_WINDOWS else {"window_ref": WINDOW_REF})
        assert decision.requires_approval is False
    assert set(TOOL_NAMES) == set(reads) | {ACT, "host.windows_screenshot", LAUNCH,
                                            "host.windows_process"}
