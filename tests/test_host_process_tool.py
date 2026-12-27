"""The process tool: references, ownership, and termination through the host.

The provider is a fake, so what this file proves is the tool surface: the schema
that accepts only a reference, the task binding, the receipt shape, and the
approval classification. The termination itself is proven against real processes
in ``test_process_tree.py``.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from sovereign_twin.context import ExecutionContext
from sovereign_twin.errors import PolicyDenied
from sovereign_twin.host import windows_tools as wt
from sovereign_twin.host.config import HostSettings
from sovereign_twin.host.policy import classify_process
from sovereign_twin.host.windows_backend import Rect, WindowInfo
from sovereign_twin.processes import ProcessIdentityError


class FakeBackend:
    def __init__(self, window: WindowInfo) -> None:
        self.window = window
        self.launched: list[str] = []

    def list_windows(self):
        return (self.window,)

    def launch(self, executable, args=()):
        self.launched.append(executable)
        return self.window


class FakeGuard:
    def __init__(self) -> None:
        self.admitted: list[str] = []

    def admit(self, holder: str) -> None:
        self.admitted.append(holder)


class Artifacts:
    def write(self, *, name, data, task_id=None, media_type="application/octet-stream", **kwargs):
        class Artifact:
            def to_dict(self):
                return {"artifact_id": "art-1", "name": name, "sha256": "0" * 64,
                        "byte_size": len(data), "media_type": media_type}

        return Artifact()


def sleeper() -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])


class StubTask:
    """The slice of a task an ExecutionContext reads: identity and taint."""

    def __init__(self, task_id: str = "task-1") -> None:
        self.task_id = task_id
        self.tainted = False


def context_for(task_id: str = "task-1") -> ExecutionContext:
    return ExecutionContext(task=StubTask(task_id), artifact_store=Artifacts())


def make_surface(pid: int):
    window = WindowInfo(handle=101, title="Notepad", class_name="Notepad", process_id=pid,
                        rect=Rect(0, 0, 800, 600), visible=True, backend="fake")
    backend = FakeBackend(window)
    surface = wt.build_surface(HostSettings(enabled=True, launch_allowlist=("notepad.exe",)),
                               backend=backend, guard=FakeGuard(), artifacts=Artifacts())
    return surface, backend


def test_a_launch_records_a_reference_to_the_process_it_started():
    process = sleeper()
    try:
        surface, _ = make_surface(process.pid)
        result = wt._handler_launch(surface, context_for(), {"executable": "notepad.exe"})
        assert result["process_ref"].startswith("p")
        assert result["process"]["pid"] == process.pid
        assert result["process_record"] == "recorded at spawn"
    finally:
        process.kill()
        process.wait(timeout=10)


def test_a_launch_whose_process_already_exited_says_so_instead_of_inventing_a_reference():
    surface, _ = make_surface(999_999_999)
    result = wt._handler_launch(surface, context_for(), {"executable": "notepad.exe"})
    assert result["process_ref"] is None
    assert "exited before its identity could be recorded" in result["process_record"]


def test_inspect_reports_the_recorded_identity_and_state():
    process = sleeper()
    try:
        surface, _ = make_surface(process.pid)
        launched = wt._handler_launch(surface, context_for(), {"executable": "notepad.exe"})
        inspected = wt._handler_process(surface, context_for(), {
            "action": "inspect", "process_ref": launched["process_ref"],
        })
        assert inspected["state"] == "running"
        assert inspected["process"]["pid"] == process.pid
        assert inspected["identity"] == "running"
    finally:
        process.kill()
        process.wait(timeout=10)


def test_a_reference_from_another_task_is_refused():
    process = sleeper()
    try:
        surface, _ = make_surface(process.pid)
        launched = wt._handler_launch(surface, context_for("task-1"), {"executable": "notepad.exe"})
        with pytest.raises(PolicyDenied):
            wt._handler_process(surface, context_for("task-2"), {
                "action": "terminate", "process_ref": launched["process_ref"],
            })
        assert process.poll() is None
    finally:
        process.kill()
        process.wait(timeout=10)


def test_an_unknown_reference_is_refused():
    surface, _ = make_surface(1)
    with pytest.raises(PolicyDenied):
        wt._handler_process(surface, context_for(), {
            "action": "inspect", "process_ref": "p" + "0" * 16,
        })


def test_terminate_ends_the_tree_and_returns_a_receipt():
    process = sleeper()
    surface, _ = make_surface(process.pid)
    launched = wt._handler_launch(surface, context_for(), {"executable": "notepad.exe"})
    receipt = wt._handler_process(surface, context_for(), {
        "action": "terminate", "process_ref": launched["process_ref"],
    })
    assert receipt["result"] == "ok", receipt
    assert receipt["order"][-1] == process.pid
    process.wait(timeout=10)


def test_terminate_of_a_pid_that_was_reused_signals_nothing():
    """A pid carrying a different creation time is a different process."""
    process = sleeper()
    try:
        surface, _ = make_surface(process.pid)
        launched = wt._handler_launch(surface, context_for(), {"executable": "notepad.exe"})
        record = surface.processes._records[launched["process_ref"]]
        forged = replace(record, identity=replace(
            record.identity, create_time=record.identity.create_time - 5.0))
        surface.processes._records[forged.ref] = forged
        receipt = wt._handler_process(surface, context_for(), {
            "action": "terminate", "process_ref": forged.ref,
        })
        assert receipt["result"] == "ok"
        assert receipt["outcomes"][0]["status"] == "exited_naturally"
        assert process.poll() is None, "the holder of the reused pid is not ours to signal"
    finally:
        process.kill()
        process.wait(timeout=10)


def test_terminate_of_a_changed_image_refuses_before_signalling_anything():
    process = sleeper()
    try:
        surface, _ = make_surface(process.pid)
        launched = wt._handler_launch(surface, context_for(), {"executable": "notepad.exe"})
        record = surface.processes._records[launched["process_ref"]]
        forged = replace(record, identity=replace(
            record.identity, exe="/nonexistent/other-binary"))
        surface.processes._records[forged.ref] = forged
        with pytest.raises(ProcessIdentityError):
            wt._handler_process(surface, context_for(), {
                "action": "terminate", "process_ref": forged.ref,
            })
        assert process.poll() is None
    finally:
        process.kill()
        process.wait(timeout=10)


def test_the_schema_accepts_no_pid_and_no_name():
    schema = wt.PROCESS_SCHEMA
    assert set(schema["properties"]) == {"action", "process_ref"}
    assert schema["additionalProperties"] is False


def test_terminate_needs_an_approval_and_inspect_does_not():
    assert classify_process({"action": "terminate", "process_ref": "p" + "0" * 16}).sensitive is True
    assert classify_process({"action": "inspect", "process_ref": "p" + "0" * 16}).sensitive is False
