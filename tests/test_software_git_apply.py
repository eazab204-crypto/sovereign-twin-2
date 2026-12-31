"""git apply: a patch with index semantics, inside the owner-work protection.

A patch either applies completely, to the working tree and the index, or it is
refused with the file untouched. A conflicting hunk is the case that proves it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.software import changes
from sovereign_twin.software import git as git_module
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
    (root / "app.py").write_bytes(("def greet():\n    return 'hi'\n").encode("utf-8"))
    (root / ".env").write_bytes(("SECRET=1\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("repo", repo)


@pytest.fixture
def task(runtime, project, workspace):
    created = runtime.tasks.create(project_id=project["project_id"], goal="patch")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def run(runtime, task, patch):
    return runtime.executor.execute(runtime.tasks.get(task.task_id), "software.git_apply", {"patch": patch})


GOOD_PATCH = (
    "--- a/app.py\n"
    "+++ b/app.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def greet():\n"
    "-    return 'hi'\n"
    "+    return 'hello'\n"
)


def test_a_patch_applies_to_the_tree_and_the_index(runtime, task, repo):
    result = run(runtime, task, GOOD_PATCH)
    assert result.result["paths"] == ["app.py"]
    assert result.result["staged"] == ["app.py"]
    assert (repo / "app.py").read_text(encoding="utf-8") == "def greet():\n    return 'hello'\n"
    assert git(repo, "diff", "--cached", "--name-only") == "app.py"
    assert result.verification["ok"] is True


def test_a_conflicting_patch_is_refused_and_the_file_is_untouched(runtime, task, repo):
    before = (repo / "app.py").read_text(encoding="utf-8")
    conflict = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def other():\n"
        "-    return 'hi'\n"
        "+    return 'no'\n"
    )
    with pytest.raises(GitError, match="apply"):
        run(runtime, task, conflict)
    assert (repo / "app.py").read_text(encoding="utf-8") == before
    assert git(repo, "diff", "--cached", "--name-only") == ""


def test_a_patch_touching_a_sensitive_file_is_refused(runtime, task, repo):
    patch = "--- a/.env\n+++ b/.env\n@@ -1 +1 @@\n-SECRET=1\n+SECRET=2\n"
    with pytest.raises(PolicyDenied, match="sensitive list"):
        run(runtime, task, patch)
    assert (repo / ".env").read_text(encoding="utf-8") == "SECRET=1\n"


def test_git_output_is_decoded_as_utf8_rather_than_the_locale(monkeypatch):
    seen: dict = {}

    class Done:
        returncode = 0
        stdout = "+سطر عربي\n".encode("utf-8")
        stderr = b""

    def fake_run(argv, **kwargs):
        seen.update(kwargs)
        return Done()

    monkeypatch.setattr(git_module.subprocess, "run", fake_run)
    assert git_module._git(Path("."), "diff") == "+سطر عربي\n"
    assert "text" not in seen, "text mode would decode with the platform code page"


def test_a_patch_reaches_git_as_bytes_with_no_translated_line_endings(monkeypatch):
    """The patch must arrive exactly as written.

    Python's text mode rewrites every \n as \r\n when it writes to a pipe on
    Windows, and git then reads a patch whose context lines carry a carriage
    return: it reported "patch does not apply" for an untouched file. The bytes
    are asserted here, on any platform, because that is the whole property.
    """
    seen: list[bytes] = []

    class Done:
        returncode = 0
        stdout = b""
        stderr = b""

    def fake_run(argv, **kwargs):
        seen.append(kwargs["input"])
        return Done()

    monkeypatch.setattr(git_module.subprocess, "run", fake_run)
    patch = "@@ -1,2 +1,2 @@\n def greet():\n-    return 'hi'\n+    return 'hello'\n"
    git_module._git(Path("."), "apply", "--index", "-", stdin=patch)
    assert seen == [patch.encode("utf-8")]
    assert b"\r\n" not in seen[0]


def test_a_patch_reaching_outside_the_workspace_is_refused(runtime, task, tmp_path):
    patch = "--- a/../outside.txt\n+++ b/../outside.txt\n@@ -1 +1 @@\n-a\n+b\n"
    with pytest.raises(Exception) as excinfo:
        run(runtime, task, patch)
    assert "outside the workspace root" in str(excinfo.value)


def test_a_patch_over_the_owners_dirty_file_is_refused(runtime, task, repo):
    (repo / "app.py").write_bytes(("def greet():\n    return 'owner edit'\n").encode("utf-8"))
    with pytest.raises(PolicyDenied, match="did not make"):
        run(runtime, task, GOOD_PATCH)


def test_an_applied_patch_is_recorded_in_the_change_set(runtime, task, repo):
    run(runtime, task, GOOD_PATCH)
    assert "app.py" in changes.for_task(runtime.ledger, task.task_id)
