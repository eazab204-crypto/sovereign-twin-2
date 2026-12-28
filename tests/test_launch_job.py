"""Per-launch job objects: the limits, and how the record uses them.

The Windows syscalls themselves are exercised in `tests/test_host_native.py`,
which runs on a Windows runner and on the owner's machine. What is proven here is
what can be proven anywhere: that the limit set cannot let a descendant break
away, and that the process record ends the job after the validated tree walk, on
both the normal path and the path where the process is already gone.

The assignment-failure test uses a fake controller on purpose. It proves the
cleanup ordering in our own code, not a Windows behaviour, and it is described
that way.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from sovereign_twin.host import launch_job as lj
from sovereign_twin.host.process_registry import ProcessRegistry
from sovereign_twin.processes import identity_of


class FakeJob:
    """A job object stand-in that records what was asked of it."""

    def __init__(self, *, members: list[int] | None = None) -> None:
        self.members = list(members or [])
        self.terminated: list[int] = []
        self.closed = False
        self.limits = lj.LaunchJob.limits

    def pids(self) -> list[int]:
        return list(self.members)

    def active_count(self) -> int:
        return len(self.members)

    def terminate(self, exit_code: int = 1) -> dict:
        self.terminated.append(exit_code)
        members = list(self.members)
        self.members = []
        self.closed = True
        return {"members": members, "terminated": True, "active_after": 0,
                "limits": self.limits.as_dict()}

    def close(self) -> None:
        self.closed = True


class FakeController:
    """The controller seam, so the failure ordering can be exercised anywhere."""

    def __init__(self, *, fail_on: str | None = None, in_job: bool = True) -> None:
        self.fail_on = fail_on
        self.in_job = in_job
        self.calls: list[str] = []
        self.terminated = False
        self.closed = False
        self._job = object()

    def create(self) -> None:
        self.calls.append("create")
        if self.fail_on == "create":
            raise RuntimeError("job could not be created")

    def attach_process_handle(self, handle) -> None:
        self.calls.append("attach")

    def assign(self, pid: int) -> None:
        self.calls.append("assign")
        if self.fail_on == "assign":
            raise RuntimeError("assignment denied")

    def verify_assignment(self, pid: int) -> bool:
        self.calls.append("verify")
        return self.in_job

    def terminate(self, exit_code: int) -> None:
        self.terminated = True

    def active_count(self) -> int:
        return 0

    def wait_dead(self, timeout_s: float) -> bool:
        return False

    def exit_code(self) -> int | None:
        return None

    def close(self) -> None:
        self.closed = True


class FakeLauncher:
    def __init__(self) -> None:
        self.spawned: list[list[str]] = []
        self.resumed = 0

    def spawn(self, command):
        self.spawned.append(list(command))

        class Spawned:
            pid = 4242
            process_handle = "handle"
            thread_handle = "thread"

        return Spawned()

    def resume(self, spawned) -> None:
        self.resumed += 1


def test_the_limit_set_cannot_break_away():
    limits = lj.LaunchJob.limits
    assert limits.limit_flags & lj.KILL_ON_JOB_CLOSE
    assert limits.breakaway_bits == 0
    assert limits.creation_flags & lj.CREATE_SUSPENDED
    assert limits.as_dict()["kill_on_job_close"] is True


def test_availability_follows_the_platform():
    """Truth about this platform, not a claim about Windows.

    On the runner and on the owner's machine pywin32 is installed, so a job can be
    created; on Linux it cannot, and the launch path falls back to the un-contained
    spawn it has always used.
    """
    assert lj.available() is (sys.platform == "win32")


def test_an_assignment_failure_terminates_the_suspended_process_and_closes_the_job():
    controller = FakeController(fail_on="assign")
    launcher = FakeLauncher()
    job = lj.LaunchJob(controller=controller, launcher=launcher)
    with pytest.raises(lj.LaunchContainmentError) as excinfo:
        job.start(["notepad.exe"])
    assert "could not be assigned" in str(excinfo.value)
    assert controller.terminated is True, "the suspended process must be ended"
    assert controller.closed is True, "the job must be closed"
    assert launcher.resumed == 0, "a process that is not in the job must never be resumed"
    assert job.closed is True


def test_an_assignment_that_does_not_hold_is_refused_before_resuming():
    controller = FakeController(in_job=False)
    launcher = FakeLauncher()
    job = lj.LaunchJob(controller=controller, launcher=launcher)
    with pytest.raises(lj.LaunchContainmentError):
        job.start(["notepad.exe"])
    assert launcher.resumed == 0
    assert controller.terminated is True


def test_a_successful_start_creates_assigns_verifies_then_resumes():
    controller = FakeController()
    launcher = FakeLauncher()
    job = lj.LaunchJob(controller=controller, launcher=launcher)
    pid = job.start(["notepad.exe"])
    assert pid == 4242
    assert controller.calls == ["create", "attach", "assign", "verify"]
    assert launcher.resumed == 1


def test_the_record_ends_the_job_after_the_validated_tree_walk():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        job = FakeJob(members=[999999])
        registry = ProcessRegistry()
        record = registry.record_launch(pid=process.pid, task_id="task-1",
                                        executable="python", job=job)
        receipt = registry.terminate(record.ref, "task-1")
        assert receipt["result"] == "ok"
        assert job.terminated == [1], "the job is ended once, after the walk"
        assert receipt["job"]["members"] == [999999]
        assert process.poll() is not None
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


def test_the_record_ends_the_job_when_the_process_is_already_gone():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    job = FakeJob()
    registry = ProcessRegistry()
    record = registry.record_launch(pid=process.pid, task_id="task-1",
                                    executable="python", job=job)
    process.kill()
    process.wait(timeout=10)
    receipt = registry.terminate(record.ref, "task-1")
    assert receipt["result"] == "ok"
    assert job.terminated == [1], "a re-parented leftover is still in the job, and it is ended"


def test_inspect_reports_the_job_members():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        job = FakeJob(members=[process.pid])
        registry = ProcessRegistry()
        record = registry.record_launch(pid=process.pid, task_id="task-1",
                                        executable="python", job=job)
        detail = registry.inspect(record.ref, "task-1")
        assert detail["job"]["members"] == [process.pid]
        assert detail["job"]["active"] == 1
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


def test_the_pid_list_handles_every_shape_pywin32_returns():
    from sovereign_twin.host.launch_job import _process_ids

    assert _process_ids((2, (100, 200))) == [100, 200]
    assert _process_ids((2, 100, 200)) == [100, 200]
    assert _process_ids({"ProcessIdList": [100, 0, 200]}) == [100, 200]
    assert _process_ids(None) == []
