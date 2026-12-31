"""WP-11: the governed engine bridge.

The engine proposes, the kernel decides. These tests use a stub engine, because
the point under test is the boundary: translation, the run's own allowlist, the
budget, refusal observations and the approval pause. The real OpenHands SDK is
an optional extra that is not installed here, so the SDK itself is not exercised.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from sovereign_twin.errors import ApprovalRequired
from sovereign_twin.software.bridge import Action, GovernedToolExecutor, RunBudget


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
    (root / "README.md").write_bytes(("hello\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def task(runtime, project, repo):
    workspace = runtime.workspaces.open("repo", repo)
    created = runtime.tasks.create(project_id=project["project_id"], goal="engine run")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def test_an_action_becomes_a_kernel_tool_call(runtime, task):
    bridge = GovernedToolExecutor(executor=runtime.executor, allowed_tools={"software.file_read"})
    observation = bridge.call(task, Action("software.file_read", {"path": "README.md"}))
    assert observation.ok is True
    assert observation.result["text"] == "hello\n"
    # and it is in the ledger as a normal tool call, not as an engine action
    assert [e for e in runtime.ledger.events(task_id=task.task_id, types=["tool.called"])]


def test_a_tool_outside_the_runs_allowlist_is_refused(runtime, task):
    bridge = GovernedToolExecutor(executor=runtime.executor, allowed_tools={"software.file_read"})
    observation = bridge.call(task, Action("software.file_write", {"path": "x.txt", "text": "x\n"}))
    assert observation.ok is False
    assert "outside this run's allowed tools" in observation.refusal


def test_a_policy_refusal_comes_back_as_an_observation(runtime, task):
    bridge = GovernedToolExecutor(executor=runtime.executor, allowed_tools={"software.file_read"})
    observation = bridge.call(task, Action("software.file_read", {"path": ".env"}))
    assert observation.ok is False
    assert "sensitive" in observation.refusal


def test_an_approval_pauses_the_run_rather_than_failing_it(runtime, task, repo):
    runtime.workspaces.trust(runtime.tasks.workspace_for_task(task.task_id))
    bridge = GovernedToolExecutor(executor=runtime.executor, allowed_tools={"software.command_run"})
    observation = bridge.call(task, Action("software.command_run", {"argv": ["python", "-c", "print(1)"]}))
    assert observation.ok is False
    assert observation.paused_for_approval is not None
    assert "approval required" in observation.refusal


def test_the_budget_stops_the_run_and_names_which_budget(runtime, task):
    bridge = GovernedToolExecutor(executor=runtime.executor, allowed_tools={"software.file_read"},
                                  budget=RunBudget(max_actions=1))
    first = bridge.call(task, Action("software.file_read", {"path": "README.md"}))
    second = bridge.call(task, Action("software.file_read", {"path": "README.md"}))
    assert first.ok is True
    assert second.ok is False
    assert "action budget" in second.refusal


def test_the_wall_clock_budget_is_named_too():
    budget = RunBudget(max_actions=100, max_wall_clock_s=1.0)
    budget.charge(2.0)
    assert budget.exhausted() == "wall-clock budget"


def test_a_budget_that_is_not_exhausted_is_none():
    assert RunBudget(max_actions=5).exhausted() is None
