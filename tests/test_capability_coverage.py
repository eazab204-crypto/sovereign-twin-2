"""Every capability a phase built is wired into the runtime, and reachable.

This is the exit criterion for a phase, stated as a test. A capability that was
built and then left reachable only from a side path, or not registered at all, is
a capability the twin does not have; this file fails until it is wired.

Two classes, because they are wired in two places on purpose:

* **runtime capabilities** are registered by `build_runtime`, so every entry
  point gets them: the Phase 0 tools, the Phase 2 software tools, and the browser
  surface (Phase 2's capability-completion work, which used to be registered only
  by the Windows host entry point and is now part of the runtime);
* **host capabilities** are the Phase 1 Windows host agent, which only exists on
  Windows and is registered by the host entry point. They must be reachable there,
  and they must not leak into the runtime registry on any platform.

Reachable means more than present: the tool has a handler, it appears in the
catalogue the planner is offered, and the policy engine can evaluate a call to it
without refusing it on principle.
"""

from __future__ import annotations

import pytest

from sovereign_twin.host import windows_tools as wt

#: tool name -> (phase, one line on what it gives the twin)
RUNTIME_CAPABILITIES: dict[str, tuple[str, str]] = {
    # -- Phase 0 -----------------------------------------------------------
    "artifact.write_text": ("0", "record a text artifact with its digest"),
    "model.complete": ("0", "ask the configured provider one question"),
    "demo.record_effect": ("0", "stand-in for an irreversible external effect"),
    "browser.extract": ("0", "open a page, read one selector, screenshot it"),
    "software.openhands_task": ("0", "run a bounded software task through OpenHands"),
    # -- Phase 2: the software engineering workforce ------------------------
    "software.file_list": ("2", "list a workspace directory"),
    "software.file_read": ("2", "read a text file"),
    "software.file_meta": ("2", "report a path's size, digest and flags"),
    "software.file_search": ("2", "search file names or contents"),
    "software.repo_map": ("2", "map a repository inside a token budget"),
    "software.file_write": ("2", "create or replace a text file"),
    "software.file_edit": ("2", "replace or insert text in a file"),
    "software.file_patch": ("2", "apply a unified diff to a file"),
    "software.file_delete": ("2", "delete a file or directory"),
    "software.file_read_sensitive": ("2", "read a file on the sensitive list, with the record"),
    "software.command_run": ("2", "run one allowlisted program with a deadline"),
    "software.command_shell": ("2", "run a shell line, off unless the owner enables it"),
    "software.test_run": ("2", "run a test command and return a verdict"),
    "software.git_status": ("2", "report the working tree"),
    "software.git_diff": ("2", "return a unified diff"),
    "software.git_log": ("2", "return recent commits"),
    "software.git_branch": ("2", "list branches"),
    "software.git_branch_create": ("2", "create a branch"),
    "software.git_switch": ("2", "switch branch"),
    "software.git_stage": ("2", "stage paths from the task's own change set"),
    "software.git_commit": ("2", "commit the task's own change set"),
    "software.git_apply": ("2", "apply a patch through git"),
    # -- Phase 2: the browser surface --------------------------------------
    "browser.session": ("2", "open, close, list or sweep browser sessions"),
    "browser.act": ("2", "click, fill, select, press or scroll on a page"),
    "browser.forms_submit": ("2", "submit a form and prove the submission"),
    "browser.tabs": ("2", "open, list, switch or close tabs"),
    "browser.download": ("2", "download a file and verify it before it is evidence"),
    "browser.screenshot": ("2", "capture the page a session is driving, as an artifact"),
}


@pytest.fixture()
def runtime(settings):
    from sovereign_twin.app import build_runtime

    rt = build_runtime(settings, start_mcp=False, build_gateway=False)
    try:
        yield rt
    finally:
        rt.close()


def test_every_runtime_capability_is_registered(runtime):
    registered = set(runtime.registry.names())
    missing = sorted(name for name in RUNTIME_CAPABILITIES if name not in registered)
    assert not missing, f"built but not reachable from the runtime: {missing}"


def test_the_runtime_registers_nothing_that_is_not_in_this_table(runtime):
    """A new tool has to be named here, so the exit criterion cannot be dodged."""
    registered = set(runtime.registry.names())
    unlisted = sorted(registered - set(RUNTIME_CAPABILITIES))
    assert not unlisted, f"registered but not named as a capability: {unlisted}"


def test_every_runtime_capability_has_a_handler_and_a_risk(runtime):
    for name in RUNTIME_CAPABILITIES:
        spec = runtime.registry.require(name)
        assert spec.handler is not None, f"{name} is registered without a handler"
        assert spec.risk is not None and spec.side_effect is not None, name
        assert spec.input_schema, f"{name} has no input schema"


def test_every_runtime_capability_is_offered_to_the_planner(runtime):
    catalogue = {entry["tool"] for entry in runtime.nodes.catalogue()}
    missing = sorted(name for name in RUNTIME_CAPABILITIES if name not in catalogue)
    assert not missing, f"registered but never offered to the planner: {missing}"


def test_the_policy_engine_can_rule_on_every_runtime_capability(runtime):
    """Present and plannable is not enough; the policy has to be able to decide."""
    from sovereign_twin.errors import PolicyDenied

    project = runtime.tasks.create_project("coverage")
    task = runtime.tasks.create(project_id=project["project_id"], goal="coverage", risk="low")
    for name, (_phase, _what) in RUNTIME_CAPABILITIES.items():
        spec = runtime.registry.require(name)
        arguments = _minimal_arguments(spec.input_schema)
        try:
            decision = runtime.policy.evaluate(task=task, tool_name=name, arguments=arguments)
        except PolicyDenied as exc:
            # A refusal that is the policy working, not the tool being absent:
            # only an approvals-disabled refusal is acceptable here.
            assert "approvals are disabled" in str(exc), f"{name} was refused: {exc}"
            continue
        assert decision.allowed is True, name
        assert decision.risk is not None, name


def test_host_capabilities_stay_on_the_host_entry_point(runtime):
    """The Phase 1 host agent is reachable, and it does not leak into the runtime."""
    from sovereign_twin.host.config import HostSettings

    registered = set(runtime.registry.names())
    leaked = sorted(name for name in wt.TOOL_NAMES if name in registered)
    assert not leaked, f"host tools leaked into the runtime registry: {leaked}"

    added = wt.register_windows_tools(runtime.registry, HostSettings(enabled=True),
                                      runtime.artifacts)
    assert set(added) == set(wt.TOOL_NAMES)


def _minimal_arguments(schema: dict) -> dict:
    """The smallest argument object the schema accepts, for a policy decision.

    Values are placeholders: this asks the policy whether the tool may be called,
    not whether the call would succeed.
    """
    properties = schema.get("properties") or {}
    required = schema.get("required") or []
    arguments: dict = {}
    for key in required:
        spec = properties.get(key) or {}
        kind = spec.get("type")
        if "enum" in spec:
            arguments[key] = spec["enum"][0]
        elif kind == "array":
            item = (spec.get("items") or {}).get("type", "string")
            arguments[key] = ["x"] if item == "string" else [1]
        elif kind == "integer":
            arguments[key] = spec.get("minimum", 1)
        elif kind == "number":
            arguments[key] = spec.get("minimum", 1)
        elif kind == "boolean":
            arguments[key] = False
        elif spec.get("pattern") == "^https?://":
            arguments[key] = "https://example.com/"
        else:
            minimum = int(spec.get("minLength") or 1)
            if minimum >= 40:      # a digest field
                arguments[key] = "a" * minimum
            elif minimum > 1:
                arguments[key] = "placeholder value"
            else:
                arguments[key] = "x"
    return arguments
