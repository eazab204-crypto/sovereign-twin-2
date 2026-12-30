"""WP-9: test execution and the outcome taxonomy.

The point of the package is that a verdict cannot be invented: PASS needs a zero
exit code and a report that was actually written, and everything that is not a
verdict is INCOMPLETE rather than a quiet pass.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from sovereign_twin.software import tests as taxonomy

PYTHON = sys.executable


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Esmail Azab", "-c", "user.email=eazab204@gmail.com", *args],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace",
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def project_dir(tmp_path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "test_sample.py").write_bytes(
        "def test_one():\n    assert 1 + 1 == 2\n\n\ndef test_two():\n    assert 'a' == 'a'\n".encode("utf-8")
    )
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def workspace(runtime, project_dir):
    return runtime.workspaces.open("proj", project_dir)


@pytest.fixture
def task(runtime, project, workspace):
    runtime.workspaces.trust(workspace.workspace_id)
    created = runtime.tasks.create(project_id=project["project_id"], goal="run tests")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def run_tests(runtime, task, **extra):
    return runtime.executor.execute(runtime.tasks.get(task.task_id), "software.test_run",
                                    {"argv": [PYTHON, "-m", "pytest", "-q"], **extra})


# -- classification rules --------------------------------------------------

def test_a_passing_report_is_pass():
    verdict = taxonomy.classify(exit_code=0, report={"ok": True, "totals": {"tests": 2, "failures": 0,
                                                                           "errors": 0, "skipped": 0},
                                                     "failed": [], "skipped": []})
    assert verdict["outcome"] == taxonomy.PASS


def test_a_zero_exit_without_a_report_is_incomplete():
    verdict = taxonomy.classify(exit_code=0, report=None)
    assert verdict["outcome"] == taxonomy.INCOMPLETE


def test_a_collection_error_is_never_pass():
    verdict = taxonomy.classify(exit_code=taxonomy.PYTEST_USAGE_ERROR, report=None)
    assert verdict["outcome"] == taxonomy.INCOMPLETE


def test_a_failing_run_without_a_report_uses_its_output():
    verdict = taxonomy.classify(exit_code=1, report=None, stdout="FAILED test_x.py::test_y - assert 1 == 2\n")
    assert verdict["outcome"] == taxonomy.FAIL
    assert verdict["failed"] == ["test_x.py::test_y"]


def test_a_timeout_is_incomplete():
    assert taxonomy.classify(exit_code=None, report=None, timed_out=True)["outcome"] == taxonomy.INCOMPLETE


def test_a_cancelled_run_is_incomplete():
    assert taxonomy.classify(exit_code=None, report=None, cancelled=True)["outcome"] == taxonomy.INCOMPLETE


def test_a_run_with_no_tests_is_incomplete():
    verdict = taxonomy.classify(exit_code=0, report={"ok": True, "totals": {"tests": 0, "failures": 0,
                                                                           "errors": 0, "skipped": 0},
                                                     "failed": [], "skipped": []})
    assert verdict["outcome"] == taxonomy.INCOMPLETE


def test_an_all_skipped_run_is_skipped():
    verdict = taxonomy.classify(exit_code=0, report={"ok": True, "totals": {"tests": 2, "failures": 0,
                                                                           "errors": 0, "skipped": 2},
                                                     "failed": [], "skipped": ["a", "b"]})
    assert verdict["outcome"] == taxonomy.SKIPPED


def test_an_unconfigured_run_is_not_run():
    verdict = taxonomy.classify(exit_code=None, report=None, configured=False, reason="no runner")
    assert verdict["outcome"] == taxonomy.NOT_RUN
    assert verdict["reason"] == "no runner"


def test_only_five_outcomes_exist():
    assert taxonomy.OUTCOMES == ("PASS", "FAIL", "INCOMPLETE", "SKIPPED", "NOT RUN")


# -- the tool --------------------------------------------------------------

def test_a_real_passing_suite_is_pass(runtime, task, project_dir):
    result = run_tests(runtime, task)
    assert result.result["verdict"]["outcome"] == taxonomy.PASS
    assert result.result["verdict"]["totals"]["tests"] == 2
    assert result.result["exit_code"] == 0
    assert result.verification["ok"] is True


def test_a_broken_test_is_fail_with_its_node_id(runtime, task, project_dir):
    (project_dir / "test_sample.py").write_bytes(b"def test_one():\n    assert 1 + 1 == 3\n")
    result = run_tests(runtime, task)
    verdict = result.result["verdict"]
    assert verdict["outcome"] == taxonomy.FAIL
    assert any("test_one" in identifier for identifier in verdict["failed"])


def test_a_command_with_no_report_is_incomplete(runtime, task):
    result = runtime.executor.execute(runtime.tasks.get(task.task_id), "software.test_run",
                                      {"argv": [PYTHON, "-c", "print('not a test runner')"]})
    assert result.result["verdict"]["outcome"] == taxonomy.INCOMPLETE


def test_the_report_is_an_artifact_with_a_hash(runtime, task):
    result = run_tests(runtime, task)
    names = [artifact["name"] for artifact in result.result["artifacts"]]
    assert "test-report.xml" in names
    report = next(a for a in result.result["artifacts"] if a["name"] == "test-report.xml")
    assert len(report["sha256"]) == 64


def test_a_timeout_is_incomplete_through_the_tool(runtime, task):
    result = runtime.executor.execute(runtime.tasks.get(task.task_id), "software.test_run",
                                      {"argv": [PYTHON, "-c", "import time; time.sleep(30)"],
                                       "timeout_s": 2})
    assert result.result["verdict"]["outcome"] == taxonomy.INCOMPLETE
    assert "deadline" in result.result["verdict"]["reason"]


def test_the_test_tool_is_registered_medium_risk(runtime):
    spec = runtime.registry.require("software.test_run")
    assert spec.risk.value == "medium"
    assert "untrusted_output" in spec.tags
