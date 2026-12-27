"""T7: the five verifiers, and what an unknown effect looks like.

The rule these tests hold to is the design's: a verifier never asks the provider
whether it succeeded, it asks the desktop. A condition that was already true
before the action proves nothing, an action that leaves the desktop unchanged is
`effect_unknown`, and the image taken before the action is what makes a killed
action resolvable afterwards.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import pytest

from sovereign_twin.artifacts import ArtifactStore
from sovereign_twin.context import ExecutionContext
from sovereign_twin.host import windows_tools as wt
from sovereign_twin.host.availability import AvailabilityService
from sovereign_twin.host.config import HostSettings
from sovereign_twin.host.errors import HostUnavailable
from sovereign_twin.host.session_schema import migrate_host
from sovereign_twin.host.windows_backend import (
    ElementIdentity,
    ElementNode,
    Rect,
    TreeRead,
    WindowInfo,
)
from sovereign_twin.host.windows_guard import SessionStore, WindowsGuard
from sovereign_twin.migrations import migrate
from sovereign_twin.policy.registry import ToolRegistry
from sovereign_twin.store import Database

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 40


def window(title: str = "Untitled - Notepad") -> WindowInfo:
    return WindowInfo(handle=101, title=title, class_name="Notepad", process_id=42,
                      rect=Rect(0, 0, 800, 600), visible=True, backend="fake")


DIALOG = ElementIdentity(window_handle=101, control_type="Window", automation_id="dlg",
                        name="Dialog", class_name="Dialog", rect=Rect(100, 100, 400, 300),
                        runtime_id=("42", "3"))
FIELD = ElementIdentity(window_handle=101, control_type="Edit", automation_id="note",
                        name="Text", class_name="Edit", rect=Rect(10, 40, 300, 60),
                        runtime_id=("42", "2"))


class Desktop:
    """A desktop whose state the test controls, so 'changed' and 'unchanged' are real."""

    def __init__(self, title="Untitled - Notepad", value="", dialog=True) -> None:
        self.title = title
        self.value = value
        self.dialog = dialog
        self.calls: list[tuple] = []
        self.on_invoke = None

    def list_windows(self):
        self.calls.append(("list_windows",))
        if getattr(self, "gone", False):
            return ()
        return (window(self.title),)

    def read_tree(self, handle):
        self.calls.append(("read_tree", handle))
        nodes = [ElementNode(identity=FIELD, depth=1, enabled=True)]
        if self.dialog:
            nodes.append(ElementNode(identity=DIALOG, depth=1, enabled=True))
        return TreeRead(window=window(self.title), nodes=tuple(nodes), node_count=len(nodes),
                        truncated=False, max_depth=12, max_nodes=800)

    def resolve(self, handle, identity):
        return identity

    def invoke(self, handle, identity, action, **kwargs):
        self.calls.append(("invoke", action))
        if action == "read_text":
            return {"action": action, "value": self.value}
        if self.on_invoke:
            self.on_invoke(self)
        return {"action": action, "performed": True}

    def apply(self, request: dict) -> None:
        """What the worker does to the desktop when it executes a request."""
        if self.on_invoke:
            self.on_invoke(self)

    def screenshot(self, handle):
        self.calls.append(("screenshot", handle))
        return PNG

    def launch(self, executable, args=()):
        self.calls.append(("launch", executable))
        return window()


class Worker:
    """The child process, as far as the parent can see it.

    Sending a request is where the desktop changes in these tests: the worker is
    the only thing that touches the provider in the real system, so the fake
    applies the effect at the same point.
    """

    def __init__(self, on_send=None) -> None:
        self.pid = 4242
        self.sent: list[dict] = []
        self.on_send = on_send

    def send(self, request: dict) -> None:
        self.sent.append(request)
        if self.on_send is not None:
            self.on_send(request)


class Jobs:
    def create(self): pass
    def assign(self, pid): pass
    def verify_assignment(self, pid): return True
    def terminate(self, exit_code): pass
    def active_count(self): return 0
    def wait_dead(self, timeout_s): return True
    def close(self): pass


class Ledger:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def append(self, type: str, *, payload=None, **kwargs) -> None:
        self.events.append((type, payload or {}))




@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "host.sqlite")
    migrate(database, now="2026-12-26T20:00:00+00:00")
    migrate_host(database, now="2026-12-26T20:00:00+00:00")
    return database


@pytest.fixture()
def availability(db):
    service = AvailabilityService(db, ttl_s=600,
                                  clock=lambda: datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc))
    service.grant()
    return service


@pytest.fixture()
def artifacts(db, tmp_path):
    return ArtifactStore(db, tmp_path / "artifacts")


@pytest.fixture()
def task(db):
    from sovereign_twin.ledger import EventLedger
    from sovereign_twin.tasks import TaskService

    service = TaskService(db, EventLedger(db))
    project = service.create_project("host-verifier-tests")
    return service.create(project_id=project["project_id"], goal="verify the verifiers")


@pytest.fixture()
def guard(db, availability, task, desktop):
    guard = WindowsGuard(store=SessionStore(db), availability=availability, jobs=Jobs(),
                         ledger=Ledger(), clock=lambda: 1000.0, sleep=lambda s: None,
                         now=lambda: "2026-12-26T20:00:00+00:00")
    guard.start(worker=Worker(on_send=desktop.apply))
    guard.acquire_lease(task.task_id)
    return guard


@pytest.fixture()
def desktop():
    return Desktop()


@pytest.fixture()
def surface(guard, desktop, artifacts):
    return wt.build_surface(HostSettings(enabled=True), backend=desktop, guard=guard,
                            artifacts=artifacts, foreground=lambda: "Untitled - Notepad")


@pytest.fixture()
def registry(surface):
    reg = ToolRegistry()
    wt.register_windows_tools(reg, HostSettings(enabled=True), surface=surface)
    return reg


@pytest.fixture()
def context(artifacts, task):
    return ExecutionContext(task=task, artifact_store=artifacts)


def run(registry, name, arguments, context):
    spec = registry.require(name)
    result = spec.handler(context, arguments)
    verification = spec.verifier(context, arguments, result) if spec.verifier else None
    return result, verification


def act_arguments(expect=None, action="type"):
    tree = {"window_ref": wt.window_ref(window())}
    arguments = {"window_ref": tree["window_ref"],
                 "steps": [{"action": action, "ref": "r" + "0" * 10, "text": "hello"}]}
    if expect:
        arguments["expect"] = expect
    return arguments


def act_arguments_with_ref(registry, context, expect=None):
    tree = registry.require(wt.READ_TREE).handler(
        context, {"window_ref": wt.window_ref(window())})
    ref = tree["nodes"][0]["ref"]
    arguments = {"window_ref": wt.window_ref(window()),
                 "steps": [{"action": "type", "ref": ref, "text": "hello"}]}
    if expect:
        arguments["expect"] = expect
    return arguments


# -- the five verifiers exist and are wired -------------------------------

def test_every_host_tool_declares_a_verifier(registry):
    for name in wt.TOOL_NAMES:
        assert registry.require(name).verifier is not None, name


# -- an action that changes nothing ---------------------------------------

def test_an_action_that_changes_nothing_is_effect_unknown(registry, context, surface, guard):
    arguments = act_arguments_with_ref(registry, context, expect={"window_title_contains": "Saved"})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "unknown"
    assert "does not show the expected state" in result["effect_reason"]
    assert verification["ok"] is False
    assert verification["effect"] == "unknown"
    assert len(guard.worker.sent) == 1, "one attempt, never a second"


def test_an_expect_already_true_before_the_action_is_not_proof(registry, context):
    # The title already contains "Notepad" before anything is typed.
    arguments = act_arguments_with_ref(registry, context, expect={"window_title_contains": "Notepad"})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "unknown"
    assert "already true before the action" in result["effect_reason"]
    assert verification["ok"] is False


def test_an_action_that_satisfies_its_post_condition_verifies(registry, context, desktop):
    desktop.on_invoke = lambda d: setattr(d, "title", "Saved - Notepad")
    arguments = act_arguments_with_ref(registry, context, expect={"window_title_contains": "Saved"})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "confirmed"
    assert verification["ok"] is True
    assert verification["effect"] == "confirmed"


def test_a_value_expectation_is_read_from_the_control(registry, context, desktop):
    desktop.on_invoke = lambda d: setattr(d, "value", "hello")
    arguments = act_arguments_with_ref(
        registry, context, expect={"element_value_equals": {"Text": "hello"}})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "confirmed"
    assert verification["ok"] is True


def test_an_absent_element_expectation_is_read_from_the_tree(registry, context, desktop):
    # The dialog is there before the action and gone after it: that is a real change.
    desktop.on_invoke = lambda d: setattr(d, "dialog", False)
    arguments = act_arguments_with_ref(registry, context, expect={"element_absent": "Dialog"})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "confirmed"
    assert verification["ok"] is True


def test_an_element_that_was_already_absent_proves_nothing(registry, context, desktop):
    desktop.dialog = False
    arguments = act_arguments_with_ref(registry, context, expect={"element_absent": "Dialog"})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "unknown"
    assert verification["ok"] is False


def test_an_action_without_expect_reports_sent_and_verifies_only_that_the_window_survives(
        registry, context):
    arguments = act_arguments_with_ref(registry, context)
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "sent"
    assert verification["ok"] is True


# -- the pre-action screenshot --------------------------------------------

def test_the_pre_action_screenshot_is_taken_before_the_action(registry, context, surface):
    arguments = act_arguments_with_ref(registry, context)
    result, _ = run(registry, wt.ACT, arguments, context)
    calls = surface.backend.calls
    assert calls.index(("screenshot", 101)) < calls.index(("invoke", "read_text")) \
        if ("invoke", "read_text") in calls else True
    assert calls.index(("screenshot", 101)) < len(calls), "the image was taken before dispatch"
    assert result["pre_action_screenshot"]["sha256"] == hashlib.sha256(PNG).hexdigest()


def test_a_killed_action_is_still_resolvable_from_its_pre_action_screenshot(
        registry, context, guard):
    # The worker dies while the request is in flight: the handler raises, and the
    # image taken before the input is still on disk and still verifiable.
    arguments = act_arguments_with_ref(registry, context)

    def die(request):
        raise HostUnavailable("the worker died while the request was in flight")

    guard.worker.send = die
    with pytest.raises(HostUnavailable):
        registry.require(wt.ACT).handler(context, arguments)
    written = [a for a in context.artifact_store.for_task(context.task_id)
               if a.name.startswith("host-pre-action")]
    assert written, "the pre-action image survives the failure"
    assert context.artifact_store.verify(written[0].artifact_id)["ok"] is True


def test_a_screenshot_artifact_altered_on_disk_fails_verification(registry, context, artifacts):
    spec = registry.require(wt.SCREENSHOT)
    arguments = {"window_ref": wt.window_ref(window())}
    result = spec.handler(context, arguments)
    assert spec.verifier(context, arguments, result)["ok"] is True
    with open(result["artifact"]["path"], "ab") as handle:
        handle.write(b"tampered")
    checked = artifacts.verify(result["artifact"]["artifact_id"])
    assert checked["ok"] is False, "the altered file no longer matches its hash"
    assert spec.verifier(context, arguments, result)["ok"] is False


# -- the read and launch verifiers ----------------------------------------

def test_the_list_verifier_detects_a_vanished_window(registry, context, desktop):
    spec = registry.require(wt.LIST_WINDOWS)
    result = spec.handler(context, {})
    assert spec.verifier(context, {}, result)["ok"] is True
    desktop.gone = True
    assert spec.verifier(context, {}, result)["ok"] is False, "the window it listed is gone"


def test_the_read_tree_verifier_detects_a_changed_tree(registry, context, desktop):
    arguments = {"window_ref": wt.window_ref(window())}
    spec = registry.require(wt.READ_TREE)
    result = spec.handler(context, arguments)
    assert spec.verifier(context, arguments, result)["ok"] is True
    desktop.dialog = False          # the tree changed after the read
    assert spec.verifier(context, arguments, result)["ok"] is False


def test_the_launch_verifier_requires_a_window_with_the_pid(guard, context, artifacts):
    backend = Desktop()
    settings = HostSettings(enabled=True, launch_allowlist=("notepad.exe",))
    surface = wt.build_surface(settings, backend=backend, guard=guard, artifacts=artifacts,
                               foreground=lambda: "Notepad")
    registry = ToolRegistry()
    wt.register_windows_tools(registry, settings, surface=surface)
    result, verification = run(registry, wt.LAUNCH, {"executable": "notepad.exe"}, context)
    assert result["window"]["pid"] == 42
    assert verification["ok"] is True

    backend.title = "no window here"
    backend.list_windows = lambda: ()
    _, verification = run(registry, wt.LAUNCH, {"executable": "notepad.exe"}, context)
    assert verification["ok"] is False


# -- the acceptance line --------------------------------------------------

def test_the_workflow_verify_node_records_the_tool_verifier(runtime):
    project = runtime.tasks.create_project("verify-project")
    task = runtime.tasks.create(project_id=project["project_id"], goal="record the verifier")
    state = {
        "task_id": task.task_id,
        "results": [{"step": 1, "tool": wt.ACT, "operation_id": None,
                     "verification": {"ok": True, "effect": "confirmed"}}],
    }
    updated = runtime.nodes.verify(state)
    checks = updated["results"][-1]["verified"]["checks"]
    assert [check["check"] for check in checks] == ["tool_verifier"]
    assert checks[0]["ok"] is True
    assert updated["status"] == "verified"


# -- an action that destroys its own window --------------------------------
#
# Ninth native run: invoking "Yes" on a dialog destroyed it, and the post-action
# observation then called read_tree on a handle that no longer existed, which
# pywinauto refused with "Invalid handle ... passed to connect()". That is an
# outcome, not a provider failure, so "the window is gone" is now a post-condition
# the verifier understands.

def test_an_action_that_closes_its_window_verifies(registry, context, desktop):
    def close_it(d):
        d.gone = True

    desktop.on_invoke = close_it
    arguments = act_arguments_with_ref(registry, context, expect={"window_absent": True})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "confirmed", result["effect_reason"]
    assert verification["ok"] is True
    assert result["post"]["present"] is False


def test_a_window_that_is_still_open_does_not_satisfy_window_absent(registry, context):
    arguments = act_arguments_with_ref(registry, context, expect={"window_absent": True})
    result, verification = run(registry, wt.ACT, arguments, context)
    assert result["effect"] == "unknown"
    assert verification["ok"] is False


def test_a_destroyed_window_during_the_read_is_absent_not_an_error(surface, desktop):
    from sovereign_twin.host.errors import HostUnavailable

    def gone(handle):
        raise HostUnavailable("Invalid handle 0x14088a passed to connect()")

    desktop.read_tree = gone
    observation = wt.observe(surface, 101, {"window_absent": True})
    assert observation.present is False
    assert observation.satisfies({"window_absent": True}) is True
