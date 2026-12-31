"""WP-5: the command engine.

The properties: a command runs as an argument vector with no shell, only an
allowlisted program runs, the environment is an allowlist, the working
directory is inside the workspace, the deadline is real and stops the whole
tree, both streams are captured separately, and an untrusted workspace cannot
run code at all.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from sovereign_twin.errors import ApprovalRequired, PolicyDenied
from sovereign_twin.policy.registry import Risk, SideEffect
from sovereign_twin.host.windows_jobs import PywinautoJobController
from sovereign_twin.software import commands, policy
from sovereign_twin.software.commands import CommandRefused

PYTHON = sys.executable

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="Windows path rules")


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Esmail Azab", "-c", "user.email=eazab204@gmail.com", *args],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace",
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("repo", repo)


@pytest.fixture
def trusted(runtime, workspace):
    runtime.workspaces.trust(workspace.workspace_id)
    return workspace


@pytest.fixture
def task(runtime, project, trusted):
    created = runtime.tasks.create(project_id=project["project_id"], goal="run commands")
    runtime.tasks.bind_workspace(created.task_id, trusted.workspace_id)
    return runtime.tasks.get(created.task_id)


def run_tool(runtime, task, argv, **extra):
    """Run the tool, approving once when the argument classifier escalates.

    These tests are about the engine: capture, deadline, containment, the
    environment. The gate itself is tested in test_software_command_policy.py,
    so an escalation here is approved rather than treated as a failure.
    """
    arguments = {"argv": argv, **extra}
    try:
        return runtime.executor.execute(runtime.tasks.get(task.task_id), "software.command_run", arguments)
    except ApprovalRequired as needed:
        runtime.approvals.decide(needed.approval_id, approved=True, decided_by="owner")
        return runtime.executor.execute(runtime.tasks.get(task.task_id), "software.command_run",
                                        arguments, approval_id=needed.approval_id)


# -- registration ----------------------------------------------------------

def test_the_command_tool_is_registered_medium_risk(runtime):
    spec = runtime.registry.require("software.command_run")
    assert spec.risk is Risk.MEDIUM
    assert spec.side_effect is SideEffect.IRREVERSIBLE
    assert "untrusted_output" in spec.tags


# -- the gate before any process ------------------------------------------

def test_an_untrusted_workspace_is_refused_before_a_process_exists(runtime, project, workspace, repo):
    created = runtime.tasks.create(project_id=project["project_id"], goal="run")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    marker = repo / "should-not-exist.txt"
    with pytest.raises(PolicyDenied, match="code execution on an untrusted workspace"):
        run_tool(runtime, runtime.tasks.get(created.task_id),
                 [PYTHON, "-c", f"open({str(marker)!r}, 'w').write('x')"])
    assert not marker.exists()


def test_a_grant_for_the_head_allows_the_command(runtime, project, workspace, repo):
    head = git(repo, "rev-parse", "HEAD")
    runtime.workspaces.grant_code_execution(workspace.workspace_id, head)
    created = runtime.tasks.create(project_id=project["project_id"], goal="run")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    result = run_tool(runtime, runtime.tasks.get(created.task_id), [PYTHON, "--version"])
    assert result.result["exit_code"] == 0


# -- capture ---------------------------------------------------------------

def test_exit_code_zero_and_both_streams(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "-c", "import sys; print('out'); print('err', file=sys.stderr)"])
    assert result.result["exit_code"] == 0
    assert result.result["stdout"].strip() == "out"
    assert result.result["stderr"].strip() == "err"
    assert result.result["timed_out"] is False
    assert result.verification["ok"] is True


def test_a_non_zero_exit_code_is_a_result_not_an_exception(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "-c", "raise SystemExit(3)"])
    assert result.result["exit_code"] == 3
    # The dict goes into the message: a bare "assert False is True" on a CI runner
    # says a verification failed without saying which check, and that is what made
    # two intermittent failures today undiagnosable from the log.
    assert result.verification["ok"] is True, result.verification


def test_the_working_directory_is_the_workspace(runtime, task, repo):
    result = run_tool(runtime, task, [PYTHON, "-c", "import os; print(os.path.basename(os.getcwd()))"])
    assert result.result["stdout"].strip() == repo.name


def test_a_cwd_outside_the_workspace_is_refused(runtime, task, tmp_path):
    with pytest.raises(Exception) as excinfo:
        run_tool(runtime, task, [PYTHON, "--version"], cwd="../")
    assert "outside the workspace root" in str(excinfo.value)


def test_shell_metacharacters_are_passed_literally(runtime, task, repo):
    payload = "a; echo pwned && touch x"
    result = run_tool(runtime, task, [PYTHON, "-c", "import sys; print(sys.argv[1])", payload])
    # The argument arrived whole, and the "&& touch x" in it created nothing.
    assert result.result["stdout"].strip() == payload
    assert not (repo / "x").exists()


def test_the_parent_environment_is_not_inherited(runtime, task, monkeypatch):
    monkeypatch.setenv("ST_SENTINEL_SECRET", "leaked")
    result = run_tool(runtime, task, [PYTHON, "-c", "import os; print(os.environ.get('ST_SENTINEL_SECRET', 'absent'))"])
    assert result.result["stdout"].strip() == "absent"


def test_output_is_truncated_with_the_full_stream_in_an_artifact(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "-c", "print('x' * 5000)"], max_output_bytes=1024)
    assert result.result["truncated"]["stdout"] is True
    assert len(result.result["stdout"]) == 1024
    assert result.result["stdout_bytes"] > 1024
    assert len(result.result["artifacts"]) == 2
    assert result.verification["ok"] is True, result.verification


def test_a_fast_command_records_a_real_duration(runtime, task):
    """A command that finishes at once still has a duration.

    This is the check that failed on CI twice with nothing to explain it: the
    verification demands a duration above zero, and on Windows the clock that
    measured it could not resolve a short command, so a real run recorded 0.0 ms
    and was reported as "no duration recorded". The measurement is the thing
    fixed; the check stays exactly as strict.
    """
    result = run_tool(runtime, task, [PYTHON, "-c", "pass"])
    assert result.result["duration_ms"] > 0, result.result["duration_ms"]
    checks = {check["check"]: check["ok"] for check in result.verification["checks"]}
    assert checks["duration_recorded"] is True
    assert result.verification["ok"] is True, result.verification


def test_the_duration_comes_from_a_clock_that_resolves_a_short_interval(monkeypatch, tmp_path):
    """The measurement uses the high-resolution clock, and a coarse one cannot pass.

    ``time.monotonic()`` is the 15.6 ms system tick on Windows, which is why a
    short command measured zero. The clock is pinned here: a fake whose monotonic
    clock refuses to be read and whose performance counter reports 40 ms must
    produce 40.0 ms, so putting the coarse clock back fails this test on every
    platform instead of only on a Windows runner.
    """
    def coarse(*_args, **_kwargs):
        raise AssertionError("the duration must not be measured with the coarse clock")

    def counter():
        # The first read starts the clock at 100.000; every later read is 100.040,
        # so however many times the run loop asks, the duration is 40 ms.
        counter.reads += 1
        return 100.000 if counter.reads == 1 else 100.040
    counter.reads = 0

    monkeypatch.setattr(commands.time, "monotonic", coarse)
    monkeypatch.setattr(commands.time, "perf_counter", counter)

    result = commands.run([PYTHON, "-c", "pass"], cwd=tmp_path)
    assert result["duration_ms"] == 40.0, result["duration_ms"]


# -- the allowlist ---------------------------------------------------------

def test_a_program_not_on_the_allowlist_is_refused(runtime, task):
    with pytest.raises(PolicyDenied, match="not on the allowlist"):
        run_tool(runtime, task, ["cowsay", "hello"])


def test_a_denied_program_is_refused_by_name(runtime, task):
    # Refused by the argument policy before the tool's handler is reached.
    with pytest.raises(PolicyDenied, match="denied"):
        run_tool(runtime, task, ["curl", "https://example.com"])


def test_the_allowlist_resolves_to_an_absolute_path(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "--version"])
    assert os.path.isabs(result.result["program"])


# -- deadline and containment ---------------------------------------------

def test_a_timeout_is_reported_with_partial_output(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "-c", "import time; print('started'); time.sleep(30)"],
                      timeout_s=1)
    assert result.result["timed_out"] is True
    assert result.result["duration_ms"] < 15000
    assert "started" in result.result["stdout"]
    assert result.verification["ok"] is True


def test_a_timeout_leaves_no_grandchild_behind(runtime, task):
    code = (
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "print('spawned', flush=True)\n"
        "time.sleep(30)\n"
    )
    result = run_tool(runtime, task, [PYTHON, "-c", code], timeout_s=2)
    assert result.result["timed_out"] is True
    assert "spawned" in result.result["stdout"]
    survivors = result.result["containment"]["survivors"]
    assert survivors in (0, None)


def test_network_is_reported_honestly(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "--version"])
    assert result.result["network_used"] in {"none", "possible", "unknown"}


def test_network_is_never_reported_as_none(runtime, task):
    """'none' is a claim about the connection table, and nothing here can make it.

    The only honest value this runtime can produce is 'unknown', and reporting it
    as 'none' would be a containment claim the code cannot support.
    """
    result = run_tool(runtime, task, [PYTHON, "--version"])
    assert result.result["network_used"] == "unknown"


# -- policy helpers --------------------------------------------------------

def test_the_classifier_marks_an_inline_program_as_elevated():
    assert policy.classify("python", ["-c", "print(1)"]) == "elevated"
    assert policy.classify("python", ["--version"]) == "routine"
    assert policy.classify("pip", ["install", "requests"]) == "elevated"


def test_the_controlled_environment_drops_unknown_keys():
    env = commands.controlled_env({"PATH": "/bin", "AWS_SECRET_ACCESS_KEY": "nope"})
    assert "PATH" in env
    assert "AWS_SECRET_ACCESS_KEY" not in env


# -- taint -----------------------------------------------------------------

def test_a_tainted_task_needs_an_approval_before_running_a_command(runtime, task, repo):
    runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_read", {"path": "README.md"})
    with pytest.raises(ApprovalRequired):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.command_run",
                                 {"argv": [PYTHON, "--version"]})


# -- cancellation ----------------------------------------------------------

def test_a_cancel_stops_a_running_command(tmp_path):
    import threading

    event = threading.Event()
    threading.Timer(0.6, event.set).start()
    result = commands.run([PYTHON, "-c", "import time; time.sleep(30)"], cwd=tmp_path,
                          timeout_s=20, cancel_token=event)
    assert result["cancelled"] is True
    assert result["timed_out"] is False
    assert result["duration_ms"] < 10000
    assert result["containment"]["signal_sent"] in {"SIGTERM to group", "taskkill /T", "job object terminate"}


def test_the_executor_can_cancel_a_registered_operation(runtime):
    import threading

    event = threading.Event()
    runtime.executor._active["op-test"] = event
    try:
        assert runtime.executor.cancel("op-test") is True
        assert event.is_set() is True
        assert [e.type for e in runtime.ledger.events(types=["tool.cancelled"])]
    finally:
        runtime.executor._active.pop("op-test", None)


def test_cancelling_something_that_is_not_running_is_false(runtime):
    assert runtime.executor.cancel("op-does-not-exist") is False


# -- output decoding -------------------------------------------------------

def test_a_child_printing_non_ascii_output_keeps_it_intact(runtime, task):
    """The child writes UTF-8 bytes; the runtime must read them back as UTF-8.

    Decoded with the Windows ANSI code page instead, this raised
    UnicodeDecodeError inside subprocess's reader thread and the output was
    lost: an Arabic path or a UTF-8 diff would have come back empty.
    """
    script = "import sys; sys.stdout.buffer.write('سطر عربي\\n'.encode('utf-8'))"
    result = run_tool(runtime, task, [PYTHON, "-c", script])
    assert result.result["stdout"] == "سطر عربي\n"


def test_a_child_printing_bytes_that_are_not_utf8_is_replaced_not_raised(runtime, task):
    script = "import sys; sys.stdout.buffer.write(b'ok \\x81 ok\\n')"
    result = run_tool(runtime, task, [PYTHON, "-c", script])
    assert result.result["stdout"].startswith("ok ")
    assert "\ufffd" in result.result["stdout"]


# -- containment owner -----------------------------------------------------

@WINDOWS_ONLY
def test_the_job_object_is_the_containment_owner_on_windows(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "--version"])
    assert result.result["containment"]["job_object"] is True


@WINDOWS_ONLY
def test_a_timeout_is_stopped_by_the_job_object_on_windows(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "-c", "import time; time.sleep(30)"], timeout_s=1)
    assert result.result["timed_out"] is True
    assert result.result["containment"]["signal_sent"] == "job object terminate"


@WINDOWS_ONLY
def test_the_taskkill_fallback_sweeps_a_real_tree_on_windows(runtime, task, monkeypatch):
    """Force the fallback, then prove the real taskkill did the sweeping.

    The job is the containment owner wherever one can be created, so the
    fallback is never chosen by itself on a working machine. It is forced here by
    making the job unavailable, and the child spawns a grandchild so that a
    taskkill that missed the tree would leave a survivor behind.
    """
    monkeypatch.setattr(commands, "_job_for", lambda *args, **kwargs: None)
    code = (
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "print('spawned', flush=True)\n"
        "time.sleep(30)\n"
    )
    result = run_tool(runtime, task, [PYTHON, "-c", code], timeout_s=2)
    containment = result.result["containment"]
    assert result.result["timed_out"] is True
    assert "spawned" in result.result["stdout"]
    assert containment["job_object"] is False
    assert containment["signal_sent"] == "taskkill /T"
    assert containment["survivors"] in (0, None)


# -- the Job Object wrapper, against a fake --------------------------------

class FakeJob:
    """A stand-in for the runtime's Job Object controller."""

    def __init__(self, *, assign_ok: bool = True):
        self.assign_ok = assign_ok
        self.created = False
        self.assigned: list[int] = []
        self.handles: list[object] = []
        self.calls: list[str] = []
        self.terminated = False
        self.closed = False

    def create(self) -> None:
        self.created = True
        self.calls.append("create")

    def attach_process_handle(self, process_handle) -> None:
        self.handles.append(process_handle)
        self.calls.append("attach")

    def assign(self, pid: int) -> None:
        self.assigned.append(pid)
        self.calls.append("assign")

    def verify_assignment(self, pid: int) -> bool:
        return self.assign_ok

    def terminate(self, exit_code: int) -> None:
        self.terminated = True

    def wait_dead(self, timeout_s: float) -> bool:
        return True

    def close(self) -> None:
        self.closed = True


def test_the_job_wrapper_assigns_and_verifies_before_trusting_the_job():
    job = FakeJob()
    got = commands._job_for(4321, platform="nt", controller_factory=lambda: job)
    assert got is job
    assert job.created is True
    assert job.assigned == [4321]


def test_the_job_wrapper_refuses_a_job_it_could_not_verify():
    job = FakeJob(assign_ok=False)
    assert commands._job_for(4321, platform="nt", controller_factory=lambda: job) is None
    assert job.closed is True


def test_the_job_wrapper_creates_then_assigns_with_the_pid_it_was_given():
    job = FakeJob()
    got = commands._job_for(4321, platform="nt", controller_factory=lambda: job)
    assert got is job
    assert job.calls == ["create", "assign"]
    assert job.assigned == [4321]


def test_the_job_wrapper_does_not_hand_the_controller_popens_own_handle():
    """A borrowed handle would be closed by the controller while Popen uses it.

    The controller opens a handle of its own from the pid, which is why the
    wrapper passes a pid and nothing else.
    """
    job = FakeJob()
    commands._job_for(4321, platform="nt", controller_factory=lambda: job)
    assert job.handles == []


def test_a_job_whose_assignment_failed_is_closed_rather_than_left_open():
    class Refusing(FakeJob):
        def assign(self, pid: int) -> None:
            raise RuntimeError("assignment needs a process handle, not a pid")

    job = Refusing()
    assert commands._job_for(4321, platform="nt", controller_factory=lambda: job) is None
    assert job.closed is True


def test_the_controller_opens_its_own_handle_when_only_a_pid_is_known():
    """The Windows defect, against a fake: assign must not depend on a handed-in handle.

    On the owner's machine the controller refused every pid-only assignment, the
    refusal was swallowed, and every command fell back to taskkill /T while the
    result still reported containment.
    """
    assigned: list[tuple[object, int]] = []
    opened: list[int] = []

    class FakeWin32Job:
        JobObjectExtendedLimitInformation = 9

        @staticmethod
        def AssignProcessToJobObject(job, handle):
            assigned.append((job, handle))

        @staticmethod
        def IsProcessInJob(handle, job):
            return True

        @staticmethod
        def CreateJobObject(attributes, name):
            return "job"

        @staticmethod
        def QueryInformationJobObject(job, kind, info=None):
            return {"BasicLimitInformation": {"LimitFlags": 0}, "ActiveProcesses": 1}

        @staticmethod
        def SetInformationJobObject(job, kind, info):
            return None

    class Controller(PywinautoJobController):
        def _require(self):
            return FakeWin32Job

        def open_process_handle(self, pid):
            opened.append(pid)
            return 4242

    controller = Controller()
    controller.create()
    controller.assign(1234)
    assert opened == [1234]
    assert assigned == [("job", 4242)]
    assert controller.verify_assignment(1234) is True


def test_a_handle_handed_in_is_the_one_used():
    """The suspended-spawn path still supplies its own handle, and it is not replaced."""
    assigned: list[tuple[object, int]] = []
    opened: list[int] = []

    class FakeWin32Job:
        @staticmethod
        def AssignProcessToJobObject(job, handle):
            assigned.append((job, handle))

    class Controller(PywinautoJobController):
        def _require(self):
            return FakeWin32Job

        def open_process_handle(self, pid):
            opened.append(pid)
            return 9999

    controller = Controller()
    controller._job = "job"
    controller.attach_process_handle(77)
    controller.assign(1234)
    assert opened == []
    assert assigned == [("job", 77)]


def test_the_job_wrapper_is_absent_off_windows():
    assert commands._job_for(4321, platform="posix", controller_factory=FakeJob) is None


def test_the_job_handle_asks_for_the_rights_the_wait_needs():
    """SYNCHRONIZE is what WaitForSingleObject needs on the process handle.

    The handle the controller opens is used for the assignment (set quota,
    terminate), for IsProcessInJob and the exit code (query), and for the wait
    after TerminateJobObject (synchronize). Leaving SYNCHRONIZE out made that
    wait fail on the real kernel, and the run then reported the taskkill
    fallback although the job had already killed the tree.
    """
    from sovereign_twin.host import windows_jobs

    assert windows_jobs.PROCESS_ACCESS & windows_jobs.SYNCHRONIZE
    assert windows_jobs.PROCESS_ACCESS & windows_jobs.PROCESS_SET_QUOTA
    assert windows_jobs.PROCESS_ACCESS & windows_jobs.PROCESS_TERMINATE
    assert windows_jobs.PROCESS_ACCESS & windows_jobs.PROCESS_QUERY_INFORMATION


class _Done:
    returncode = 0


class _Process:
    pid = 99
    returncode = None

    def wait(self, timeout=None):
        return 0


def test_a_terminated_job_is_not_reported_as_taskkill(monkeypatch):
    """A failed wait after a successful terminate is a measurement problem."""

    class Flaky(FakeJob):
        def wait_dead(self, timeout_s: float) -> bool:
            raise OSError("WaitForSingleObject needs SYNCHRONIZE")

    calls: list[list[str]] = []
    monkeypatch.setattr(commands, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(commands.subprocess, "run",
                        lambda argv, **kwargs: calls.append(argv) or _Done())

    job = Flaky()
    outcome = commands._terminate(_Process(), job)
    assert job.terminated is True
    assert outcome["signal_sent"] == "job object terminate"
    assert outcome["job_object"] is True
    assert "wait after terminate failed" in outcome["job_error"]
    assert calls == [], "a job that terminated must not be finished with taskkill"


def test_a_job_that_cannot_terminate_falls_back_to_taskkill(monkeypatch):
    class Refusing(FakeJob):
        def terminate(self, exit_code: int) -> None:
            raise RuntimeError("TerminateJobObject refused")

    calls: list[list[str]] = []
    monkeypatch.setattr(commands, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(commands.subprocess, "run",
                        lambda argv, **kwargs: calls.append(argv) or _Done())

    outcome = commands._terminate(_Process(), Refusing())
    assert outcome["signal_sent"] == "taskkill /T"
    assert "terminate failed" in outcome["job_error"]
    assert calls and calls[0][:3] == ["taskkill", "/F", "/T"]


def test_termination_prefers_the_job_object_over_taskkill():
    job = FakeJob()

    class Process:
        pid = 99
        returncode = None

        def wait(self, timeout=None):
            return 0

    outcome = commands._terminate(Process(), job)
    assert job.terminated is True
    assert outcome["signal_sent"] == "job object terminate"
    assert outcome["job_object"] is True
