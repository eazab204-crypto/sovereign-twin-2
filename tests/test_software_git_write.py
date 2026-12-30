"""WP-8: git write tools and owner-work protection.

The rule under test: a task can branch, stage and commit its own change set and
nothing else. A path the owner had already dirtied is never carried into a
task's commit.
"""

from __future__ import annotations

import os

import subprocess
from pathlib import Path

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.software import changes
from sovereign_twin.software import files
from sovereign_twin.software.git import GitError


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
    # The product commits with the repository's own git identity, so the fixture
    # gives the repository one: a fresh CI runner has no global identity and git
    # refuses to commit without it.
    git(root, "config", "user.name", "Esmail Azab")
    git(root, "config", "user.email", "eazab204@gmail.com")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("repo", repo)


@pytest.fixture
def task(runtime, project, workspace):
    created = runtime.tasks.create(project_id=project["project_id"], goal="commit work")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def run(runtime, task, tool, arguments=None):
    return runtime.executor.execute(runtime.tasks.get(task.task_id), tool, arguments or {})


def edit(runtime, task, path="src/app.py", text="def greet():\n    return 'hello'\n"):
    before = files.digest(Path(runtime.workspaces.get(
        runtime.tasks.workspace_for_task(task.task_id)).root) / path)
    return run(runtime, task, "software.file_write", {"path": path, "text": text, "base_sha256": before})


# -- registration ----------------------------------------------------------

def test_the_four_git_write_tools_are_registered(runtime):
    for name in ("software.git_branch_create", "software.git_switch",
                 "software.git_stage", "software.git_commit"):
        spec = runtime.registry.require(name)
        assert spec.side_effect.value == "write"
        assert spec.requires_approval is False


# -- the change set --------------------------------------------------------

def test_a_write_records_the_path_in_the_change_set(runtime, task, repo):
    edit(runtime, task)
    assert changes.for_task(runtime.ledger, task.task_id) == ["src/app.py"]


def test_staging_a_path_the_task_did_not_change_is_refused(runtime, task, repo):
    (repo / "README.md").write_text("owner's own edit\n", encoding="utf-8")
    with pytest.raises(PolicyDenied, match="was not changed by this task"):
        run(runtime, task, "software.git_stage", {"paths": ["README.md"]})


def test_an_owner_dirty_path_is_never_committed(runtime, task, repo):
    (repo / "README.md").write_text("owner's own edit\n", encoding="utf-8")
    git(repo, "add", "README.md")  # the owner staged their own work
    edit(runtime, task)
    run(runtime, task, "software.git_stage", {"paths": ["src/app.py"]})
    with pytest.raises(PolicyDenied, match="refusing to commit the owner's work"):
        run(runtime, task, "software.git_commit", {"message": "task change"})
    assert git(repo, "log", "-1", "--pretty=%s") == "first"


# -- branch, stage, commit -------------------------------------------------

def test_a_branch_can_be_created(runtime, task, repo):
    result = run(runtime, task, "software.git_branch_create", {"name": "task-1"})
    assert "task-1" in result.result["branches"]


def test_switching_is_refused_when_the_tree_has_changes(runtime, task, repo):
    git(repo, "branch", "other")
    (repo / "README.md").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(GitError, match="uncommitted changes"):
        run(runtime, task, "software.git_switch", {"name": "other"})


def test_switching_works_on_a_clean_tree(runtime, task, repo):
    git(repo, "branch", "other")
    result = run(runtime, task, "software.git_switch", {"name": "other"})
    assert result.result["branch"] == "other"
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "other"


def test_the_full_cycle_branch_edit_stage_commit(runtime, task, repo):
    run(runtime, task, "software.git_branch_create", {"name": "task-2"})
    run(runtime, task, "software.git_switch", {"name": "task-2"})
    edit(runtime, task)
    run(runtime, task, "software.git_stage", {"paths": ["src/app.py"]})
    result = run(runtime, task, "software.git_commit", {"message": "return hello"})
    assert result.result["files"] == ["src/app.py"]
    assert result.result["sha"] == git(repo, "rev-parse", "HEAD")
    assert git(repo, "log", "-1", "--pretty=%s") == "return hello"
    assert git(repo, "show", "--name-only", "--pretty=format:", "HEAD").split() == ["src/app.py"]
    assert git(repo, "status", "--porcelain") == ""


def test_a_commit_without_a_git_identity_says_what_to_set(runtime, task, repo, monkeypatch):
    """A repository with no identity is git's rule, and the refusal names the fix.

    A fresh CI runner has no global git identity, and "Author identity unknown"
    on its own leaves a runtime user with nothing to do.
    """
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    git(repo, "config", "--unset", "user.name")
    git(repo, "config", "--unset", "user.email")
    run(runtime, task, "software.file_write",
        {"path": "README.md", "text": "changed\n",
         "base_sha256": files.digest(repo / "README.md")})
    run(runtime, task, "software.git_stage", {"paths": ["README.md"]})
    with pytest.raises(GitError, match="no git identity"):
        run(runtime, task, "software.git_commit", {"message": "no identity"})


def test_a_commit_with_nothing_staged_is_refused(runtime, task, repo):
    with pytest.raises(GitError, match="nothing is staged"):
        run(runtime, task, "software.git_commit", {"message": "empty"})


def test_an_empty_commit_message_is_refused(runtime, task, repo):
    edit(runtime, task)
    run(runtime, task, "software.git_stage", {"paths": ["src/app.py"]})
    with pytest.raises(Exception):
        run(runtime, task, "software.git_commit", {"message": "   "})
