"""WP-6: the argument-sensitive policy.

The allowlist decides which programs exist. This decides which *calls* are
routine, which need the owner, and which are refused outright, by reading the
argv rather than the tool name.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from sovereign_twin.errors import ApprovalRequired, PolicyDenied
from sovereign_twin.software.config import WorkspaceSettings
from sovereign_twin.software.policy import SoftwarePolicy, inspect_command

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
def repo(tmp_path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def task(runtime, project, repo):
    workspace = runtime.workspaces.open("repo", repo)
    runtime.workspaces.trust(workspace.workspace_id)
    created = runtime.tasks.create(project_id=project["project_id"], goal="policy")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def run_tool(runtime, task, argv):
    return runtime.executor.execute(runtime.tasks.get(task.task_id), "software.command_run", {"argv": argv})


# -- the engine is the software policy ------------------------------------

def test_the_runtime_uses_the_software_policy(runtime):
    assert isinstance(runtime.policy, SoftwarePolicy)


# -- escalations -----------------------------------------------------------

def test_an_install_escalates_to_an_approval(runtime, task):
    with pytest.raises(ApprovalRequired):
        run_tool(runtime, task, ["pip", "install", "requests"])


def test_npm_install_escalates(runtime, task):
    with pytest.raises(ApprovalRequired):
        run_tool(runtime, task, ["npm", "install"])


def test_an_inline_program_escalates(runtime, task):
    with pytest.raises(ApprovalRequired):
        run_tool(runtime, task, [PYTHON, "-c", "print(1)"])


def test_a_plain_run_is_routine_and_needs_no_approval(runtime, task):
    result = run_tool(runtime, task, [PYTHON, "--version"])
    assert result.result["exit_code"] == 0
    assert result.decision.requires_approval is False


def test_an_argument_that_only_looks_like_a_url_does_not_escalate():
    # The false-positive control: a URL in an argument is text, not a network tool.
    assert inspect_command({"argv": ["python", "script.py", "https://example.com"]}).escalate is False
    assert inspect_command({"argv": ["git", "log", "--", "curl.txt"]}).escalate is False


# -- denials ---------------------------------------------------------------

@pytest.mark.parametrize("program", ["curl", "wget", "nc", "ssh", "scp", "powershell", "bash"])
def test_network_and_shell_programs_are_denied(program):
    with pytest.raises(PolicyDenied, match="denied"):
        inspect_command({"argv": [program, "https://example.com"]})


def test_git_push_is_denied():
    with pytest.raises(PolicyDenied, match="remote mutation"):
        inspect_command({"argv": ["git", "push", "origin", "main"]})


def test_git_status_is_not_denied():
    assert inspect_command({"argv": ["git", "status"]}).escalate is False


# -- the shell tool --------------------------------------------------------

def test_the_shell_is_off_by_default(runtime, task):
    # Policy gates the tool before its handler, so the refusal is proved after
    # the approval: an approved call still cannot use a disabled shell.
    arguments = {"command": "echo hi"}
    with pytest.raises(ApprovalRequired) as excinfo:
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.command_shell", arguments)
    runtime.approvals.decide(excinfo.value.approval_id, approved=True, decided_by="owner")
    with pytest.raises(PolicyDenied, match="is off"):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.command_shell", arguments,
                                 approval_id=excinfo.value.approval_id)


def test_the_shell_is_critical_and_approval_gated(runtime):
    spec = runtime.registry.require("software.command_shell")
    assert spec.requires_approval is True
    assert spec.risk.value == "critical"


def test_the_shell_setting_comes_from_the_environment():
    assert WorkspaceSettings.from_env({}).shell_enabled is False
    assert WorkspaceSettings.from_env({"ST_SOFTWARE_SHELL": "1"}).shell_enabled is True
