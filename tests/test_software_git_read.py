"""WP-7: the git read tools.

Four tools that report what the repository is doing and cannot change it. Every
fact is compared with what git itself printed.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from sovereign_twin.software import git as git_read
from sovereign_twin.software.git import GitError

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
    (root / "README.md").write_bytes(("hello\n").encode("utf-8"))
    (root / "src").mkdir()
    (root / "src" / "app.py").write_bytes(("def greet():\n    return 'hi'\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def empty_repo(tmp_path) -> Path:
    root = tmp_path / "fresh"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("repo", repo)


@pytest.fixture
def task(runtime, project, workspace):
    created = runtime.tasks.create(project_id=project["project_id"], goal="inspect")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def run(runtime, task, tool, arguments=None):
    return runtime.executor.execute(runtime.tasks.get(task.task_id), tool, arguments or {})


# -- registration ----------------------------------------------------------

def test_the_four_git_read_tools_are_registered(runtime):
    for name in ("software.git_status", "software.git_diff", "software.git_log", "software.git_branch"):
        spec = runtime.registry.require(name)
        assert spec.risk.value == "low"
        assert spec.side_effect.value == "read"
        assert "untrusted_output" in spec.tags


# -- status ----------------------------------------------------------------

def test_a_clean_repository_reports_clean(runtime, task, repo):
    result = run(runtime, task, "software.git_status")
    assert result.result["clean"] is True
    assert result.result["head"] == git(repo, "rev-parse", "HEAD")
    assert result.result["branch"] == "main"


def test_staged_and_unstaged_changes_are_separated(runtime, task, repo):
    (repo / "README.md").write_bytes(("changed\n").encode("utf-8"))
    (repo / "src" / "app.py").write_bytes(("staged\n").encode("utf-8"))
    git(repo, "add", "src/app.py")
    (repo / "new.txt").write_bytes(("untracked\n").encode("utf-8"))
    result = run(runtime, task, "software.git_status")
    assert [entry["path"] for entry in result.result["staged"]] == ["src/app.py"]
    assert [entry["path"] for entry in result.result["unstaged"]] == ["README.md"]
    assert result.result["untracked"] == ["new.txt"]
    assert result.result["clean"] is False


# -- diff ------------------------------------------------------------------

def test_the_working_tree_diff_matches_git(runtime, task, repo):
    (repo / "README.md").write_bytes(("goodbye\n").encode("utf-8"))
    result = run(runtime, task, "software.git_diff")
    assert result.result["diff"].strip() == git(repo, "diff", "--no-color")
    assert result.result["changed_files"] == ["README.md"]


def test_a_diff_can_be_limited_to_a_path(runtime, task, repo):
    (repo / "README.md").write_bytes(("x\n").encode("utf-8"))
    (repo / "src" / "app.py").write_bytes(("y\n").encode("utf-8"))
    result = run(runtime, task, "software.git_diff", {"paths": ["README.md"]})
    assert "README.md" in result.result["diff"]
    assert "src/app.py" not in result.result["diff"]


def test_a_diff_of_a_non_ascii_file_reads_back_intact(runtime, task, repo):
    """git output is decoded as UTF-8, not with the Windows ANSI code page."""
    (repo / "README.md").write_bytes(("سطر عربي\n").encode("utf-8"))
    result = run(runtime, task, "software.git_diff")
    assert "سطر عربي" in result.result["diff"]


def test_the_staged_diff_is_available(runtime, task, repo):
    (repo / "README.md").write_bytes(("staged\n").encode("utf-8"))
    git(repo, "add", "README.md")
    result = run(runtime, task, "software.git_diff", {"staged": True})
    assert "+staged" in result.result["diff"]


def test_a_diff_of_one_commit(runtime, task, repo):
    (repo / "README.md").write_bytes(("second\n").encode("utf-8"))
    git(repo, "commit", "-qam", "second")
    head = git(repo, "rev-parse", "HEAD")
    result = run(runtime, task, "software.git_diff", {"commit": head})
    assert "+second" in result.result["diff"]


# -- log and branches ------------------------------------------------------

def test_the_log_lists_commits_with_their_files(runtime, task, repo):
    result = run(runtime, task, "software.git_log", {"limit": 5})
    assert result.result["count"] == 1
    commit = result.result["commits"][0]
    assert commit["subject"] == "first"
    assert commit["sha"] == git(repo, "rev-parse", "HEAD")
    assert sorted(commit["files"]) == ["README.md", "src/app.py"]


def test_the_branch_tool_names_the_current_branch(runtime, task, repo):
    git(repo, "branch", "feature")
    result = run(runtime, task, "software.git_branch")
    assert result.result["current"] == "main"
    assert sorted(result.result["branches"]) == ["feature", "main"]


# -- edge cases ------------------------------------------------------------

def test_a_directory_that_is_not_a_repository_is_a_clear_error(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(GitError, match="not a git repository"):
        git_read.status(plain)


def test_a_repository_with_no_commits_reports_no_head(empty_repo):
    result = git_read.status(empty_repo)
    assert result["head"] is None
    assert result["clean"] is True


def test_a_diff_reads_taint_the_task(runtime, task, repo):
    (repo / "README.md").write_bytes(("x\n").encode("utf-8"))
    run(runtime, task, "software.git_diff")
    assert runtime.tasks.get(task.task_id).tainted is True


def test_a_path_that_looks_like_an_option_is_not_read_as_one(runtime, task, repo):
    # '--' goes before the paths, so a path called --upload-pack is a path.
    (repo / "--weird-name").write_bytes(("x\n").encode("utf-8"))
    result = run(runtime, task, "software.git_status")
    assert result.result["untracked"] == ["--weird-name"]


@WINDOWS_ONLY
def test_a_repository_path_with_spaces_and_non_ascii_works(runtime, project, tmp_path):
    root = tmp_path / "مشروع repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "ملف.txt").write_bytes(("x\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    workspace = runtime.workspaces.open("spaced", root)
    created = runtime.tasks.create(project_id=project["project_id"], goal="inspect")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    result = runtime.executor.execute(runtime.tasks.get(created.task_id), "software.git_status", {})
    assert result.result["clean"] is True
