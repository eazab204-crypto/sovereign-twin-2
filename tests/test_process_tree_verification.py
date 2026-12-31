"""FIX-3: the survivor sweep answers about the tree, and unknown is not zero.

The old sweep counted processes carrying the original pid, which says nothing
about the children that pid started, and the verifier accepted ``None`` - "we
could not tell" - as if it were zero. These tests use real processes where the
platform can host them and say plainly where it cannot.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sovereign_twin.software import commands
from sovereign_twin.software.verify import FAIL, PASS, verify_task

POSIX = os.name != "nt"
#: A parent that starts a long-lived child and then waits: the shape a timeout has
#: to contain.
TREE = (
    "import subprocess, sys, time\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
    "time.sleep(120)\n"
)


def _verify_with_containment(containment):
    from sovereign_twin.ids import sha256_text
    diff_text = "diff --git a/app.py b/app.py\n"
    return verify_task(root=Path("/tmp"), claimed=["app.py"], staged=["app.py"], owner_paths=[],
                       diff_text=diff_text, diff_digest=sha256_text(diff_text), artifacts=[],
                       receipt_ok=True, test_verdict={"outcome": PASS, "report": "junit"},
                       containment=containment)


@pytest.mark.skipif(not POSIX, reason="the process group is a POSIX facility")
def test_a_timeout_leaves_a_verified_empty_tree(tmp_path):
    result = commands.run([sys.executable, "-c", TREE], cwd=tmp_path, timeout_s=1.0)
    containment = result["containment"]
    assert result["timed_out"] is True
    assert containment["survivors_state"] == commands.SURVIVORS_NONE
    assert containment["survivors"] == 0
    assert containment["survivors_method"]


@pytest.mark.skipif(not POSIX, reason="the process group is a POSIX facility")
def test_a_live_tree_is_counted_before_it_is_terminated(tmp_path):
    process = subprocess.Popen([sys.executable, "-c", TREE], start_new_session=True)
    try:
        time.sleep(1.5)
        sweep = commands._survivors(process.pid, pgid=os.getpgid(process.pid))
        assert sweep["state"] == commands.SURVIVORS_SOME
        assert sweep["count"] >= 2, sweep  # the parent and the child it started
    finally:
        try:
            os.killpg(os.getpgid(process.pid), 9)
        except OSError:
            pass
        process.wait(timeout=10)


def test_an_unavailable_measurement_is_unknown_not_zero(monkeypatch):
    monkeypatch.setitem(sys.modules, "psutil", None)  # makes `import psutil` fail
    sweep = commands._survivors(os.getpid())
    assert sweep["state"] == commands.SURVIVORS_UNKNOWN
    assert sweep["count"] is None


def test_verification_fails_when_the_survivor_count_is_unknown():
    result = _verify_with_containment([{"survivors": None, "survivors_state": "unknown"}])
    check = next(c for c in result["checks"] if c["check"] == "no_orphans")
    assert check["ok"] is False
    assert result["outcome"] == FAIL


def test_verification_passes_only_on_a_verified_zero():
    result = _verify_with_containment([{"survivors": 0, "survivors_state": "verified_zero"}])
    check = next(c for c in result["checks"] if c["check"] == "no_orphans")
    assert check["ok"] is True
    assert result["outcome"] == PASS


def test_verification_fails_on_a_confirmed_survivor():
    result = _verify_with_containment([{"survivors": 1, "survivors_state": "survivors"}])
    check = next(c for c in result["checks"] if c["check"] == "no_orphans")
    assert check["ok"] is False


class FakeJob:
    """The JobController seam, with the accounting count under the test's control."""

    def __init__(self, active: int | Exception):
        self.active = active
        self.terminated = False
        self.waited = False

    def terminate(self, exit_code: int) -> None:
        self.terminated = True

    def wait_dead(self, timeout_s: float) -> bool:
        self.waited = True
        return True

    def active_count(self) -> int:
        if isinstance(self.active, Exception):
            raise self.active
        return self.active


def _finished_process() -> subprocess.Popen:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(timeout=10)
    return process


def test_a_job_that_reports_zero_active_processes_is_verified_zero():
    job = FakeJob(0)
    outcome = commands._terminate(_finished_process(), job)
    assert job.terminated is True and job.waited is True
    assert outcome["survivors"] == 0
    assert outcome["survivors_state"] == commands.SURVIVORS_NONE
    assert "ActiveProcesses" in outcome["survivors_method"]


def test_a_job_that_reports_active_processes_reports_survivors():
    outcome = commands._terminate(_finished_process(), FakeJob(3))
    assert outcome["survivors"] == 3
    assert outcome["survivors_state"] == commands.SURVIVORS_SOME


def test_a_failed_job_query_falls_through_to_a_measurement_not_to_zero():
    outcome = commands._terminate(_finished_process(), FakeJob(RuntimeError("query failed")))
    assert "active count unavailable" in (outcome["job_error"] or "")
    assert outcome["survivors_state"] in {commands.SURVIVORS_NONE, commands.SURVIVORS_SOME,
                                          commands.SURVIVORS_UNKNOWN}
    # Whatever the fallback says, it never reports a zero it did not measure.
    if outcome["survivors_state"] == commands.SURVIVORS_UNKNOWN:
        assert outcome["survivors"] is None


@pytest.mark.skipif(POSIX, reason="the job object is a Windows API; this is the native E3 case")
def test_a_real_job_object_reaches_zero_active_processes(tmp_path):
    from sovereign_twin.host.windows_jobs import PywinautoJobController

    controller = PywinautoJobController()
    controller.create()
    process = subprocess.Popen([sys.executable, "-c", TREE])
    controller.assign(process.pid)
    assert controller.verify_assignment(process.pid) is True
    controller.terminate(1)
    assert controller.wait_dead(10) is True
    assert controller.active_count() == 0
    controller.close()
