"""T6: the five tools, their schemas, and the gate in front of them.

At E1 the provider is a fake and the worker is a fake, so what these tests prove
is the tool surface: the five names, the schemas the registry can enforce, the
refusals that happen before a handler runs, and the gate every write passes
through. What they cannot prove - that pywinauto clicks the right control on a
real desktop - is T9's job.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from datetime import datetime, timezone

import pytest
from jsonschema import Draft202012Validator

from sovereign_twin.context import ExecutionContext
from sovereign_twin.errors import PolicyDenied
from sovereign_twin.host import windows_tools as wt
from sovereign_twin.host.availability import AvailabilityService
from sovereign_twin.host.config import HostSettings
from sovereign_twin.host.errors import DesktopUnavailable, HostUnavailable, StaleRef
from sovereign_twin.host.session_schema import migrate_host
from sovereign_twin.host.windows_backend import (
    ElementIdentity,
    ElementNode,
    Rect,
    TreeRead,
    WindowInfo,
)
from sovereign_twin.host.windows_guard import SessionStore, WindowsGuard
from sovereign_twin.policy.registry import ToolRegistry
from sovereign_twin.store import Database

# -- fakes ----------------------------------------------------------------

WINDOW = WindowInfo(handle=101, title="Notepad", class_name="Notepad", process_id=42,
                    rect=Rect(0, 0, 800, 600), visible=True, backend="fake")
OTHER = WindowInfo(handle=202, title="Calculator", class_name="CalcFrame", process_id=43,
                   rect=Rect(900, 0, 1200, 400), visible=True, backend="fake")

BUTTON = ElementIdentity(window_handle=101, control_type="Button", automation_id="ok",
                         name="OK", class_name="Button", rect=Rect(10, 10, 60, 30),
                         runtime_id=("42", "1"))
FIELD = ElementIdentity(window_handle=101, control_type="Edit", automation_id="note",
                        name="Text", class_name="Edit", rect=Rect(10, 40, 300, 60),
                        runtime_id=("42", "2"))

TREE = TreeRead(
    window=WINDOW,
    nodes=(
        ElementNode(identity=BUTTON, depth=1, enabled=True),
        ElementNode(identity=FIELD, depth=1, enabled=True),
    ),
    node_count=2, truncated=False, max_depth=12, max_nodes=800,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class FakeBackend:
    def __init__(self, windows=(WINDOW, OTHER), image=PNG, launch_window=WINDOW) -> None:
        self.windows = tuple(windows)
        self.image = image
        self.launch_window = launch_window
        self.calls: list[tuple] = []
        self.launched: list[tuple[str, tuple]] = []

    def list_windows(self):
        self.calls.append(("list_windows",))
        return self.windows

    def read_tree(self, window_handle):
        self.calls.append(("read_tree", window_handle))
        return TREE

    def resolve(self, window_handle, identity):
        self.calls.append(("resolve", window_handle, identity.name))
        return identity

    def invoke(self, window_handle, identity, action, **kwargs):
        self.calls.append(("invoke", action))
        return {"action": action, "performed": True}

    def screenshot(self, window_handle):
        self.calls.append(("screenshot", window_handle))
        return self.image

    def launch(self, executable, args=()):
        self.calls.append(("launch", executable))
        self.launched.append((executable, tuple(args)))
        return self.launch_window


class FakeWorker:
    def __init__(self, pid: int = 4242) -> None:
        self.pid = pid
        self.sent: list[dict] = []

    def send(self, request: dict) -> None:
        self.sent.append(request)


class FakeJobs:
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


class Task:
    """The slice of a Phase 0 task an ExecutionContext needs."""

    def __init__(self, task_id: str = "tsk-1") -> None:
        self.task_id = task_id
        self.tainted = False


class Artifacts:
    def __init__(self) -> None:
        self.written: list[dict] = []

    def write(self, *, name, data, task_id=None, media_type="application/octet-stream", **kwargs):
        self.written.append({"name": name, "bytes": data, "task_id": task_id,
                             "media_type": media_type})

        class Artifact:
            def to_dict(self_inner):
                return {"artifact_id": f"art-{len(self.written)}", "name": name,
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "byte_size": len(data), "media_type": media_type}

        return Artifact()


# -- fixtures -------------------------------------------------------------

@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "host.sqlite")
    migrate_host(database, now="2026-12-26T20:00:00+00:00")
    return database


@pytest.fixture()
def availability(db):
    service = AvailabilityService(db, ttl_s=600,
                                  clock=lambda: datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc))
    service.grant()
    return service


@pytest.fixture()
def guard(db, availability):
    jobs, worker = FakeJobs(), FakeWorker()
    guard = WindowsGuard(store=SessionStore(db), availability=availability, jobs=jobs,
                         ledger=Ledger(), clock=lambda: 1000.0, sleep=lambda s: None,
                         now=lambda: "2026-12-26T20:00:00+00:00")
    guard.start(worker=worker)
    guard.acquire_lease("tsk-1")
    return guard


@pytest.fixture()
def surface(guard, availability):
    return wt.build_surface(HostSettings(enabled=True), backend=FakeBackend(), guard=guard,
                            artifacts=Artifacts(), foreground=lambda: "Notepad")


@pytest.fixture()
def context():
    return ExecutionContext(task=Task(), artifact_store=Artifacts())


@pytest.fixture()
def registry(surface):
    reg = ToolRegistry()
    wt.register_windows_tools(reg, HostSettings(enabled=True), surface=surface)
    return reg


def call(registry, name, arguments, context):
    return registry.require(name).handler(context, arguments)


def window_ref_for(surface, window=WINDOW):
    return wt.window_ref(window)


# -- registration ---------------------------------------------------------

def test_the_five_tools_register_with_valid_draft_2020_12_schemas(registry):
    assert registry.names() == sorted(wt.TOOL_NAMES)
    for spec in registry.all():
        Draft202012Validator.check_schema(spec.input_schema)
        assert spec.input_schema["additionalProperties"] is False
        assert spec.source == "host"


def test_the_risk_classes_match_the_approved_table(registry):
    risks = {name: registry.require(name).risk.value for name in wt.TOOL_NAMES}
    assert risks == {
        wt.LIST_WINDOWS: "low",
        wt.READ_TREE: "low",
        wt.SCREENSHOT: "low",
        wt.ACT: "medium",
        wt.LAUNCH: "high",
        wt.PROCESS: "high",
    }
    assert registry.require(wt.LAUNCH).requires_approval is True
    assert registry.require(wt.ACT).requires_approval is False


def test_a_disabled_host_registers_nothing():
    reg = ToolRegistry()
    assert wt.register_windows_tools(reg, HostSettings(enabled=False)) == []
    assert reg.names() == []


def test_an_unregistered_tool_is_refused(registry):
    with pytest.raises(PolicyDenied):
        registry.require("host.windows_delete_files")
    with pytest.raises(PolicyDenied):
        registry.validate_arguments("host.windows_delete_files", {})


# -- the schema boundary --------------------------------------------------

@pytest.mark.parametrize("arguments", [
    {"window_ref": "w" + "a" * 10, "steps": [{"action": "click"} for _ in range(9)]},
    {"window_ref": "w" + "a" * 10, "steps": [{"action": "explode"}]},
    {"window_ref": "w" + "a" * 10, "steps": [{"action": "click", "ref": "nope"}]},
    {"window_ref": "not-a-window-ref", "steps": [{"action": "click"}]},
    {"window_ref": "w" + "a" * 10, "steps": []},
    {"window_ref": "w" + "a" * 10, "steps": [{"action": "click", "shell": "rm -rf /"}]},
])
def test_invalid_arguments_are_rejected_at_the_schema_boundary(registry, arguments):
    with pytest.raises(PolicyDenied):
        registry.validate_arguments(wt.ACT, arguments)


def test_nine_steps_are_refused_before_the_handler_runs(registry, surface, context):
    arguments = {"window_ref": "w" + "a" * 10, "steps": [{"action": "click"} for _ in range(9)]}
    with pytest.raises(PolicyDenied):
        registry.validate_arguments(wt.ACT, arguments)
    assert surface.backend.calls == [], "the provider was never reached"


def test_an_unknown_action_is_refused_by_the_enum(registry):
    with pytest.raises(PolicyDenied):
        registry.validate_arguments(wt.ACT, {"window_ref": "w" + "a" * 10,
                                             "steps": [{"action": "format_disk"}]})


def test_a_malformed_element_ref_is_rejected(registry):
    with pytest.raises(PolicyDenied):
        registry.validate_arguments(wt.ACT, {"window_ref": "w" + "a" * 10,
                                             "steps": [{"action": "click", "ref": "r-1"}]})


# -- reads ----------------------------------------------------------------

def test_list_windows_returns_a_ref_for_every_window(registry, context):
    result = call(registry, wt.LIST_WINDOWS, {}, context)
    assert result["count"] == 2
    refs = [window["ref"] for window in result["windows"]]
    assert refs == [wt.window_ref(WINDOW), wt.window_ref(OTHER)]
    assert result["windows"][0]["title"] == "Notepad"
    assert result["windows"][0]["pid"] == 42


def test_a_window_ref_is_bound_to_the_title(registry, context):
    ref = wt.window_ref(WINDOW)
    moved = WindowInfo(handle=101, title="Notepad - saved", class_name="Notepad",
                       process_id=42, rect=Rect(0, 0, 800, 600), visible=True, backend="fake")
    with pytest.raises(StaleRef):
        wt.resolve_window([moved], ref)
    with pytest.raises(StaleRef):
        wt.resolve_window([OTHER], "wnot-a-ref")


def test_read_tree_issues_refs_that_act_can_use(registry, context):
    tree = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    assert tree["node_count"] == 2
    refs = [node["ref"] for node in tree["nodes"]]
    assert all(refs), "both elements are distinguishable, so both get a reference"
    result = call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                     "steps": [{"action": "click", "ref": refs[0]}]}, context)
    assert result["sent"] == 1


def test_a_second_read_of_the_same_window_still_issues_refs(registry, context):
    # The tenth native run: the second read of a window issued no references at
    # all, because every element it had already registered was counted as a
    # collision with itself. A read that cannot be followed by an action is a read
    # that cannot be used, so this pins the second read and the action after it.
    first = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    second = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    assert [n["ref"] for n in second["nodes"]] == [n["ref"] for n in first["nodes"]]
    assert all(n["ref"] for n in second["nodes"]), second
    assert second["refs_refused"] == 0
    assert all(n["ref_refusal"] is None for n in second["nodes"])
    result = call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                     "steps": [{"action": "click", "ref": second["nodes"][0]["ref"]}]},
                  context)
    assert result["sent"] == 1


def test_an_elevated_target_is_refused_before_anything_is_sent(registry, context, monkeypatch):
    # The boundary the design has always claimed: a target above the host is
    # refused with a statement, not discovered when the operating system refuses
    # the input.
    from sovereign_twin.host import integrity
    from sovereign_twin.host.errors import AccessDeniedByIntegrity

    monkeypatch.setattr(integrity, "own_level", lambda: "medium")
    monkeypatch.setattr(integrity, "level_for_pid", lambda pid: "high")
    with pytest.raises(AccessDeniedByIntegrity) as excinfo:
        call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                "steps": [{"action": "click", "ref": "r0"}]}, context)
    assert "higher integrity" in str(excinfo.value)
    assert excinfo.value.detail["target_integrity"] == "high"


def test_an_ordinary_target_records_both_integrity_levels(registry, context, monkeypatch):
    from sovereign_twin.host import integrity

    monkeypatch.setattr(integrity, "own_level", lambda: "medium")
    monkeypatch.setattr(integrity, "level_for_pid", lambda pid: "medium")
    tree = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    result = call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                     "steps": [{"action": "click", "ref": tree["nodes"][0]["ref"]}]},
                  context)
    assert result["integrity"] == {"host": "medium", "target": "medium"}


def test_an_unknown_integrity_does_not_block_an_ordinary_action(registry, context, monkeypatch):
    # A token that cannot be read is not evidence of elevation, and the operating
    # system's own refusal is still behind this.
    from sovereign_twin.host import integrity

    monkeypatch.setattr(integrity, "own_level", lambda: "unknown")
    monkeypatch.setattr(integrity, "level_for_pid", lambda pid: "unknown")
    tree = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    result = call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                     "steps": [{"action": "click", "ref": tree["nodes"][0]["ref"]}]},
                  context)
    assert result["sent"] == 1


def test_the_integrity_probe_answers_without_raising_off_windows():
    from sovereign_twin.host import integrity

    assert integrity.level_for_pid(0) == "unknown"
    assert integrity.level_for_pid(os.getpid()) in {"unknown", "medium", "high", "low",
                                                    "system", "untrusted"}
    assert integrity.target_is_above_us("high", "medium") is True
    assert integrity.target_is_above_us("medium", "medium") is False
    assert integrity.target_is_above_us("high", "high") is False


def test_the_host_has_no_path_to_elevation():
    # The claim is "the design forbids elevation and has no path to it". That is
    # checkable: nothing in the host may ask Windows to raise its own privileges.
    source = Path("src/sovereign_twin/host/integrity.py").read_text(encoding="utf-8")
    for forbidden in ("ShellExecute", "runas", "AdjustTokenPrivileges",
                      "CreateProcessWithLogonW", "SetTokenInformation"):
        assert forbidden not in source, forbidden
    host = "\n".join(Path(p).read_text(encoding="utf-8")
                      for p in Path("src/sovereign_twin/host").glob("*.py"))
    for forbidden in ("ShellExecute", "AdjustTokenPrivileges", "CreateProcessWithLogonW"):
        assert forbidden not in host, forbidden


def test_an_expectation_can_name_a_control_type_when_a_label_shares_the_name():
    # A Win32 combo box is named after its label, so "Choice" is both a static and
    # the combo. The verifier must be able to say which one it means.
    from sovereign_twin.host.windows_tools import _find
    from sovereign_twin.host.windows_backend import ElementIdentity, ElementNode, Rect, TreeRead

    def node(name, control_type, handle):
        return ElementNode(
            identity=ElementIdentity(window_handle=1, control_type=control_type,
                                     automation_id="", name=name, class_name="",
                                     rect=Rect(), runtime_id=(str(handle),)),
            enabled=True, depth=0, children=())

    tree = TreeRead(window=None, nodes=[node("Choice", "Text", 1),
                                        node("Choice", "ComboBox", 2)],
                    node_count=2, truncated=False, max_nodes=100, max_depth=5)
    assert _find(tree, "Choice").runtime_id == ("1",)
    assert _find(tree, "ComboBox:Choice").runtime_id == ("2",)
    assert _find(tree, "Edit:Choice") is None


def test_reads_need_no_owner_grant(db):
    # A read is a background operation: no grant, and it still works.
    service = AvailabilityService(db, ttl_s=600,
                                  clock=lambda: datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc))
    guard = WindowsGuard(store=SessionStore(db), availability=service, jobs=FakeJobs(),
                         ledger=Ledger(), clock=lambda: 1000.0, sleep=lambda s: None,
                         now=lambda: "2026-12-26T20:00:00+00:00")
    guard.start(worker=FakeWorker())
    surface = wt.build_surface(HostSettings(enabled=True), backend=FakeBackend(), guard=guard,
                               artifacts=Artifacts(), foreground=lambda: "Notepad")
    registry = ToolRegistry()
    wt.register_windows_tools(registry, HostSettings(enabled=True), surface=surface)
    context = ExecutionContext(task=Task(), artifact_store=Artifacts())
    assert call(registry, wt.LIST_WINDOWS, {}, context)["count"] == 2


# -- writes are gated -----------------------------------------------------

def test_no_action_without_grant_is_refused_at_the_tool(registry, surface, context, availability):
    availability.revoke("the owner took the desktop back")
    with pytest.raises(DesktopUnavailable):
        call(registry, wt.SCREENSHOT, {"window_ref": wt.window_ref(WINDOW)}, context)
    assert surface.backend.calls == [], "nothing reached the provider"


def test_act_dispatches_one_request_per_step(registry, context, guard):
    tree = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    refs = [node["ref"] for node in tree["nodes"]]
    result = call(registry, wt.ACT, {
        "window_ref": wt.window_ref(WINDOW),
        "steps": [{"action": "click", "ref": refs[0]},
                  {"action": "type", "ref": refs[1], "text": "hello"}],
    }, context)
    assert result["sent"] == 2
    sent = guard.worker.sent
    assert [request["action"] for request in sent] == ["click", "type_text"]
    assert sent[1]["text"] == "hello"
    assert guard.state == "idle"


def test_act_refuses_an_action_that_needs_a_ref_but_has_none(registry, context):
    with pytest.raises(PolicyDenied):
        call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                "steps": [{"action": "click"}]}, context)


def test_act_refuses_a_ref_that_was_never_issued(registry, context):
    with pytest.raises(StaleRef):
        call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                "steps": [{"action": "click", "ref": "r0123456789"}]}, context)


def test_screenshot_is_an_artifact_with_its_hash(registry, context):
    result = call(registry, wt.SCREENSHOT, {"window_ref": wt.window_ref(WINDOW)}, context)
    assert result["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert result["artifact"]["sha256"] == result["sha256"]
    assert result["artifact"]["media_type"] == "image/png"
    assert context.artifact_store.written[0]["bytes"] == PNG


def test_screenshot_refuses_an_empty_image(registry, surface, context):
    surface.backend.image = b""
    with pytest.raises(HostUnavailable):
        call(registry, wt.SCREENSHOT, {"window_ref": wt.window_ref(WINDOW)}, context)


# -- launch ---------------------------------------------------------------

def test_launch_refuses_when_no_allowlist_is_configured(registry, context):
    with pytest.raises(PolicyDenied):
        call(registry, wt.LAUNCH, {"executable": "notepad.exe"}, context)


def test_launch_refuses_an_executable_outside_the_allowlist(guard, context):
    surface = wt.build_surface(HostSettings(enabled=True, launch_allowlist=("notepad.exe",)),
                               backend=FakeBackend(), guard=guard, artifacts=Artifacts(),
                               foreground=lambda: "Notepad")
    registry = ToolRegistry()
    wt.register_windows_tools(registry, HostSettings(enabled=True), surface=surface)
    with pytest.raises(PolicyDenied):
        call(registry, wt.LAUNCH, {"executable": "powershell.exe"}, context)
    assert surface.backend.launched == [], "nothing was started"


def test_launch_starts_an_allowed_executable_through_the_provider(guard, context):
    backend = FakeBackend()
    surface = wt.build_surface(HostSettings(enabled=True, launch_allowlist=("notepad.exe",)),
                               backend=backend, guard=guard, artifacts=Artifacts(),
                               foreground=lambda: "Notepad")
    registry = ToolRegistry()
    wt.register_windows_tools(registry, HostSettings(enabled=True), surface=surface)
    result = call(registry, wt.LAUNCH, {"executable": "notepad.exe", "arguments": ["notes.txt"]},
                  context)
    assert backend.launched == [("notepad.exe", ("notes.txt",))]
    assert result["window"]["title"] == "Notepad"


def test_launch_is_refused_without_a_grant(guard, context, availability):
    backend = FakeBackend()
    surface = wt.build_surface(HostSettings(enabled=True, launch_allowlist=("notepad.exe",)),
                               backend=backend, guard=guard, artifacts=Artifacts(),
                               foreground=lambda: "Notepad")
    registry = ToolRegistry()
    wt.register_windows_tools(registry, HostSettings(enabled=True), surface=surface)
    availability.revoke("the owner took the desktop back")
    with pytest.raises(DesktopUnavailable):
        call(registry, wt.LAUNCH, {"executable": "notepad.exe"}, context)
    assert backend.launched == []


# -- the surface without a session ---------------------------------------

def test_a_write_without_a_live_session_is_refused(context):
    settings = HostSettings(enabled=True, launch_allowlist=("notepad.exe",))
    surface = wt.build_surface(settings, backend=FakeBackend())
    registry = ToolRegistry()
    wt.register_windows_tools(registry, settings, surface=surface)
    with pytest.raises(HostUnavailable):
        call(registry, wt.SCREENSHOT, {"window_ref": wt.window_ref(WINDOW)}, context)
    with pytest.raises(HostUnavailable):
        call(registry, wt.LAUNCH, {"executable": "notepad.exe"}, context)


# -- the schema must accept what the host issues ---------------------------
#
# Sixth native run: PolicyDenied "arguments failed validation for host.windows_act"
# on the executor path, because the schema's ref pattern allowed 6 to 12 hex
# characters and the implementation issues 16. The schema was wrong; the arguments
# were right. The patterns are now built from the constants, and this test drives a
# real reference through the real validator.

def test_a_reference_the_host_issued_passes_the_tool_schema(registry, context):
    tree = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    ref = tree["nodes"][0]["ref"]
    arguments = {"window_ref": wt.window_ref(WINDOW),
                 "steps": [{"action": "click", "ref": ref}]}
    assert registry.validate_arguments(wt.ACT, arguments) == arguments


def test_the_screenshot_schema_accepts_a_window_ref(registry, context):
    arguments = {"window_ref": wt.window_ref(WINDOW)}
    assert registry.validate_arguments(wt.SCREENSHOT, arguments) == arguments


def test_a_reference_from_another_length_is_still_refused(registry):
    with pytest.raises(PolicyDenied):
        registry.validate_arguments(wt.ACT, {"window_ref": "w" + "a" * 10,
                                             "steps": [{"action": "click", "ref": "r" + "a" * 5}]})


# -- the worker's answer is read, not assumed ------------------------------
#
# Seventh native run: host.windows_act dispatched and never read the reply, so a
# refusal inside the child left the parent reporting "sent" and the caller
# learning nothing. These two tests are the round trip that was missing.

class AnsweringWorker(FakeWorker):
    def __init__(self, answer: dict) -> None:
        super().__init__()
        self.answer = answer
        self.reads = 0

    def receive(self, timeout_s=None):
        self.reads += 1
        return dict(self.answer)


def test_a_worker_refusal_reaches_the_caller(registry, context, guard):
    tree = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    ref = tree["nodes"][0]["ref"]
    guard.worker = AnsweringWorker({"ok": False, "error": "StaleRef",
                                    "message": "the element is gone"})
    with pytest.raises(HostUnavailable) as excinfo:
        call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                "steps": [{"action": "click", "ref": ref}]}, context)
    assert "StaleRef" in str(excinfo.value)
    assert "the element is gone" in str(excinfo.value)
    assert excinfo.value.detail["answer"]["error"] == "StaleRef"


def test_a_worker_answer_is_recorded_in_the_result(registry, context, guard):
    tree = call(registry, wt.READ_TREE, {"window_ref": wt.window_ref(WINDOW)}, context)
    ref = tree["nodes"][0]["ref"]
    guard.worker = AnsweringWorker({"ok": True, "result": {"performed": True}})
    result = call(registry, wt.ACT, {"window_ref": wt.window_ref(WINDOW),
                                     "steps": [{"action": "click", "ref": ref}]}, context)
    assert result["answers"] == [{"ok": True, "result": {"performed": True}}]
    assert guard.worker.reads == 1, "one answer per step"
