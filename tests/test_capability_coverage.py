"""Every capability a phase built is wired into the runtime, and reachable.

This is the exit criterion for a phase, stated as a test. A capability that was
built and then left reachable only from a side path, or not registered at all, is
a capability the twin does not have; this file fails until it is wired.

Two classes, because they are wired in two places on purpose:

* **runtime capabilities** are registered by `build_runtime`, so every entry
  point gets them: the Phase 0 tools, the Phase 2 software tools, and the browser
  surface (Phase 2's capability-completion work, which used to be registered only
  by the Windows host entry point and is now part of the runtime);
* **host capabilities** are the Phase 1 Windows host agent. They used to be
  registered only by the host entry point; they are registered by `build_runtime`
  now, on Windows and only when the owner has enabled the host. The boundary the
  Phase 1 documents drew ("the host entry point registers them") has therefore
  moved deliberately: same registry, same policy engine, same approvals, same
  ledger, one place they are wired. On any other platform they are absent, and
  that absence is asserted here too.

Reachable means more than present: the tool has a handler, it appears in the
catalogue the planner is offered, and the policy engine can evaluate a call to it
without refusing it on principle.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sovereign_twin.app import build_runtime
from sovereign_twin.host import windows_tools as wt
from sovereign_twin.host.config import HostSettings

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


#: The Phase 1 host agent: Windows only, and only when the owner enables it.
HOST_CAPABILITIES: dict[str, str] = {
    "host.windows_list_windows": "list this desktop's top-level windows",
    "host.windows_read_tree": "read one window's accessibility tree",
    "host.windows_screenshot": "capture a window or a region of it",
    "host.windows_act": "invoke, click, type, select, focus or close in a window",
    "host.windows_launch": "start an executable from the owner's allowlist",
    "host.windows_process": "inspect or terminate a process this host launched",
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
    unlisted = sorted(registered - set(RUNTIME_CAPABILITIES) - set(HOST_CAPABILITIES))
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


def test_the_host_capability_table_matches_the_host_tools():
    """A host tool that is built but not named here fails this, like the rest."""
    assert set(HOST_CAPABILITIES) == set(wt.TOOL_NAMES)


def test_the_runtime_registers_the_host_tools_only_on_windows(settings, monkeypatch):
    """The platform is the gate: present on Windows, absent everywhere else.

    The suite runs on both, so this asserts whichever side it is on rather than
    assuming Linux. On the Windows runners it is also the end-to-end proof of
    the wiring: `build_runtime` built a real surface and registered the six.
    """
    import sys

    monkeypatch.setenv("ST_HOST_ENABLED", "1")
    rt = build_runtime(settings, start_mcp=False, build_gateway=False)
    try:
        registered = set(rt.registry.names())
        present = sorted(name for name in HOST_CAPABILITIES if name in registered)
        if sys.platform == "win32":
            assert present == sorted(HOST_CAPABILITIES), (
                f"Windows did not register the host tools: {present}")
            assert set(rt.host_tools) == set(HOST_CAPABILITIES)
        else:
            assert present == [], f"host tools registered off Windows: {present}"
            assert rt.host_tools == []
    finally:
        rt.close()


def test_the_runtime_registers_the_host_tools_on_windows(settings, monkeypatch):
    """Windows: same registry, same policy engine, one place they are wired.

    The platform is what opens the gate, so the test opens it the only way it
    can on a Linux box: the platform is set, and the surface builder is stubbed
    (a real surface needs a Windows desktop, which this test does not have).
    """
    monkeypatch.setenv("ST_HOST_ENABLED", "1")
    monkeypatch.setattr("sovereign_twin.app.sys.platform", "win32")
    surface = SimpleNamespace(settings=HostSettings(enabled=True))
    monkeypatch.setattr("sovereign_twin.host.windows_tools.build_surface",
                        lambda *args, **kwargs: surface)

    rt = build_runtime(settings, start_mcp=False, build_gateway=False)
    try:
        registered = set(rt.registry.names())
        missing = sorted(name for name in HOST_CAPABILITIES if name not in registered)
        assert not missing, f"documented host capabilities not reachable from the runtime: {missing}"
        assert set(rt.host_tools) == set(HOST_CAPABILITIES)

        # The classifier is installed, not merely the tools: a sensitive host
        # call is escalated on every path that evaluates policy.
        assert type(rt.policy).__name__ == "HostPolicyEngine"
        assert rt.executor.policy is rt.policy and rt.nodes.policy is rt.policy

        # Reachable also means offered to the planner, and decidable by policy.
        catalogue = {entry["tool"] for entry in rt.nodes.catalogue()}
        assert not sorted(name for name in HOST_CAPABILITIES if name not in catalogue)

        project = rt.tasks.create_project("host-coverage")
        task = rt.tasks.create(project_id=project["project_id"], goal="coverage", risk="low")
        for name in HOST_CAPABILITIES:
            spec = rt.registry.require(name)
            assert spec.handler is not None and spec.input_schema
            decision = rt.policy.evaluate(task=task, tool_name=name,
                                          arguments=_minimal_arguments(spec.input_schema))
            assert decision.allowed is True, name

        # The classifier composes with the software rules instead of replacing
        # them. A host engine built on the bare PolicyEngine would let a command
        # the software policy denies reach process creation; the CI host job
        # caught exactly that before this assertion existed.
        from sovereign_twin.software.policy import SoftwarePolicy

        assert isinstance(rt.policy, SoftwarePolicy), (
            "the host classifier replaced the software rules instead of extending them")
        escalated = rt.policy.evaluate(
            task=task, tool_name="software.command_run",
            arguments={"argv": ["python", "-m", "pytest"]},
        )
        assert escalated.requires_approval is True, escalated.reasons
    finally:
        rt.close()


def test_a_disabled_host_registers_nothing_itself(runtime):
    """With the host switched off, the runtime has none and registering adds none."""
    from sovereign_twin.host.config import HostSettings

    assert wt.register_windows_tools(runtime.registry, HostSettings(enabled=False),
                                     runtime.artifacts) == []


#: Reference shapes the host tools require: a window, an element, a process.
_PATTERN_SAMPLES = {
    "^w[0-9a-f]{10}$": "w0123456789",
    "^r[0-9a-f]{16}$": "r0123456789abcdef",
    "^p[0-9a-f]{16}$": "p0123456789abcdef",
}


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
            items = spec.get("items") or {}
            item = items.get("type", "string")
            if item == "object":
                arguments[key] = [_minimal_arguments(items)]
            else:
                arguments[key] = ["x"] if item == "string" else [1]
        elif kind == "integer":
            arguments[key] = spec.get("minimum", 1)
        elif kind == "number":
            arguments[key] = spec.get("minimum", 1)
        elif kind == "boolean":
            arguments[key] = False
        elif spec.get("pattern") == "^https?://":
            arguments[key] = "https://example.com/"
        elif spec.get("pattern"):
            arguments[key] = _PATTERN_SAMPLES.get(
                spec["pattern"], "x" * max(1, int(spec.get("minLength") or 1)))
        else:
            minimum = int(spec.get("minLength") or 1)
            if minimum >= 40:      # a digest field
                arguments[key] = "a" * minimum
            elif minimum > 1:
                arguments[key] = "placeholder value"
            else:
                arguments[key] = "x"
    return arguments
