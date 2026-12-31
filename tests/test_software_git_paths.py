"""FIX-2: git paths are read NUL-separated, so a name is never split.

``git diff --cached --name-only`` prints one path per line and the old code
called ``.split()`` on it. ``my notes.md`` then became two paths, which disagreed
with the change set the task recorded and with the owner-dirty set: the checks
ran, and passed for the wrong reason. These tests use a real repository and real
git, not captured output.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.software import git as git_read

SPACED = "my notes.md"
SPACED_DIR = "docs and notes/read me.md"
UNICODE = "café - نسخة.md"
TABBED = "col\tumn.md"


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=Esmail Azab",
         "-c", "user.email=eazab204@gmail.com", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    # A fresh CI runner has no global git identity and git refuses to commit
    # without one; the product commits with the repository's own identity.
    git(root, "config", "user.name", "Esmail Azab")
    git(root, "config", "user.email", "eazab204@gmail.com")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


def write(root: Path, name: str, text: str = "content\n") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("name", [
    pytest.param(SPACED, id="space"),
    pytest.param(SPACED_DIR, id="directory-with-space"),
    pytest.param(UNICODE, id="unicode"),
    pytest.param(TABBED, id="tab",
                 marks=pytest.mark.skipif(os.name == "nt",
                                          reason="Windows forbids control characters in file names")),
])
def test_a_name_with_special_characters_stages_as_one_path(repo, name):
    write(repo, name)
    staged = git_read.stage(repo, [name])["staged"]
    assert staged == [name]


def test_several_mixed_names_stage_together(repo):
    names = [SPACED, SPACED_DIR, UNICODE, "plain.md"]
    for name in names:
        write(repo, name)
    staged = git_read.stage(repo, names)
    assert sorted(staged["staged"]) == sorted(names)


def test_a_commit_reports_the_exact_names_it_committed(repo):
    names = [SPACED, UNICODE]
    for name in names:
        write(repo, name)
    git_read.stage(repo, names)
    result = git_read.commit(repo, "two names")
    assert sorted(result["files"]) == sorted(names)
    assert sorted(git_read.staged_paths(repo)) == []


def test_status_reports_a_unicode_name_as_the_name_itself(repo):
    write(repo, UNICODE)
    state = git_read.status(repo)
    assert state["untracked"] == [UNICODE]


def test_status_reports_a_spaced_name_as_one_staged_path(repo):
    write(repo, SPACED)
    git_read.stage(repo, [SPACED])
    state = git_read.status(repo)
    assert [entry["path"] for entry in state["staged"]] == [SPACED]


def test_the_diff_tool_names_the_files_it_changed(repo):
    write(repo, SPACED)
    git_read.stage(repo, [SPACED])
    reported = git_read.diff(repo, staged=True)
    assert reported["changed_files"] == [SPACED]


def test_an_owner_file_with_a_space_is_not_committed_by_a_task(runtime, project, repo):
    """The owner-dirty protection has to see the whole name, not half of it."""
    write(repo, SPACED, "the owner's own work\n")
    git(repo, "add", "--", SPACED)  # staged by the owner, not by the task
    workspace = runtime.workspaces.open("repo", repo)
    runtime.workspaces.trust(workspace.workspace_id)
    created = runtime.tasks.create(project_id=project["project_id"], goal="commit")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    task = runtime.tasks.get(created.task_id)
    with pytest.raises(PolicyDenied, match="not changed by this task"):
        runtime.executor.execute(task, "software.git_commit", {"message": "mine"})
