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

import pytest

from sovereign_twin.errors import ApprovalRequired, PolicyDenied
from sovereign_twin.policy.registry import Risk, SideEffect
from sovereign_twin.software import commands, policy
from sovereign_twin.software.commands import CommandRefused

PYTHON = sys.executable


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Esmail Azab", "-c", "user.email=eazab204@gmail.com", *args],
        capture_output=True, text=True,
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
    return runtime.executor.execute(runtime.tasks.get(task.task_id), "software.command_run",
                                    {"argv": argv, **extra})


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
    assert result.verification["ok"] is True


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
    assert result.verification["ok"] is True


# -- the allowlist ---------------------------------------------------------

def test_a_program_not_on_the_allowlist_is_refused(runtime, task):
    with pytest.raises(PolicyDenied, match="not on the allowlist"):
        run_tool(runtime, task, ["cowsay", "hello"])


def test_a_denied_program_is_refused_by_name(runtime, task):
    with pytest.raises(PolicyDenied, match="denied list"):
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
        run_tool(runtime, runtime.tasks.get(task.task_id), [PYTHON, "--version"])
