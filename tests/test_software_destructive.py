"""WP-4: the two operations that need a person.

Deleting a file and reading a sensitive one are both high risk and both
approval-gated. These tests prove the gate: without an approval bound to the
exact path nothing happens, and with one the change is recorded.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from sovereign_twin.errors import ApprovalInvalid, ApprovalRequired, PolicyDenied
from sovereign_twin.policy.registry import Risk, SideEffect
from sovereign_twin.software import files
from sovereign_twin.software.files import EditRefused
from sovereign_twin.software.workspace import WorkspaceEscape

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
    (root / "old.txt").write_bytes(("remove me\n").encode("utf-8"))
    (root / "keep").mkdir()
    (root / "keep" / "inner.txt").write_bytes(("x\n").encode("utf-8"))
    (root / ".env").write_bytes(("SECRET=1\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("repo", repo)


@pytest.fixture
def task(runtime, project, workspace):
    created = runtime.tasks.create(project_id=project["project_id"], goal="destructive")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def approve(runtime, task, tool: str, arguments: dict) -> str:
    """Run once to raise the approval, approve it as the owner, return its id."""
    with pytest.raises(ApprovalRequired) as excinfo:
        runtime.executor.execute(runtime.tasks.get(task.task_id), tool, arguments)
    approval_id = excinfo.value.approval_id
    runtime.approvals.decide(approval_id, approved=True, decided_by="owner")
    return approval_id


# -- registration ----------------------------------------------------------

def test_both_tools_are_high_risk_and_approval_gated(runtime):
    for name in ("software.file_delete", "software.file_read_sensitive"):
        spec = runtime.registry.require(name)
        assert spec.risk is Risk.HIGH
        assert spec.requires_approval is True
    assert runtime.registry.require("software.file_delete").side_effect is SideEffect.IRREVERSIBLE
    assert runtime.registry.require("software.file_read_sensitive").side_effect is SideEffect.READ


# -- deleting --------------------------------------------------------------

def test_a_delete_without_approval_changes_nothing(runtime, task, repo):
    with pytest.raises(ApprovalRequired):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": "old.txt"})
    assert (repo / "old.txt").exists()


def test_a_delete_with_an_approval_removes_the_file_and_is_verified(runtime, task, repo):
    before = files.digest(repo / "old.txt")
    approval_id = approve(runtime, task, "software.file_delete", {"path": "old.txt"})
    result = runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                      {"path": "old.txt"}, approval_id=approval_id)
    assert result.result["deleted"] is True
    assert result.result["sha256"] == before
    assert not (repo / "old.txt").exists()
    assert result.verification["ok"] is True


def test_an_approval_for_one_path_does_not_cover_another(runtime, task, repo):
    approval_id = approve(runtime, task, "software.file_delete", {"path": "old.txt"})
    with pytest.raises(ApprovalInvalid):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": "README.md"}, approval_id=approval_id)
    assert (repo / "README.md").exists()


def test_a_non_empty_directory_is_refused(runtime, task, repo):
    approval_id = approve(runtime, task, "software.file_delete", {"path": "keep"})
    with pytest.raises(EditRefused, match="does not delete a tree"):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": "keep"}, approval_id=approval_id)
    assert (repo / "keep" / "inner.txt").exists()


def test_deleting_outside_the_workspace_is_refused(runtime, task, tmp_path):
    (tmp_path / "outside.txt").write_bytes(("x\n").encode("utf-8"))
    # The approval comes first, because policy gates the tool before its handler
    # runs; the refusal has to hold even for an approved call.
    approval_id = approve(runtime, task, "software.file_delete", {"path": "../outside.txt"})
    with pytest.raises(WorkspaceEscape):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": "../outside.txt"}, approval_id=approval_id)
    assert (tmp_path / "outside.txt").exists()


def test_deleting_a_sensitive_name_is_refused_even_with_an_approval(runtime, task, repo):
    approval_id = approve(runtime, task, "software.file_delete", {"path": ".env"})
    with pytest.raises(PolicyDenied, match="sensitive list"):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": ".env"}, approval_id=approval_id)
    assert (repo / ".env").exists()


def test_deleting_inside_dot_git_is_refused(runtime, task):
    approval_id = approve(runtime, task, "software.file_delete", {"path": ".git/config"})
    with pytest.raises(PolicyDenied, match="inside .git"):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": ".git/config"}, approval_id=approval_id)


def test_a_delete_shows_up_in_git(runtime, task, repo):
    approval_id = approve(runtime, task, "software.file_delete", {"path": "old.txt"})
    runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                             {"path": "old.txt"}, approval_id=approval_id)
    changed = [line.strip() for line in git(repo, "status", "--porcelain").splitlines()]
    assert changed == ["D old.txt"]


@WINDOWS_ONLY
def test_a_read_only_file_is_refused_on_windows(runtime, task, repo):
    target = repo / "locked.txt"
    target.write_bytes(("x\n").encode("utf-8"))
    target.chmod(0o444)
    approval_id = approve(runtime, task, "software.file_delete", {"path": "locked.txt"})
    with pytest.raises(Exception) as excinfo:
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": "locked.txt"}, approval_id=approval_id)
    assert "cannot delete" in str(excinfo.value) or "PermissionError" in str(excinfo.value)
    assert target.exists()


# -- reading a sensitive file ---------------------------------------------

def test_an_approval_id_that_exists_only_as_text_is_not_an_approval(runtime, task, repo):
    """The gate reads the approvals store, never a string a tool result produced."""
    # An id that is not in the store is refused as unknown, not treated as consent.
    with pytest.raises(ApprovalInvalid, match="unknown approval"):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_delete",
                                 {"path": "README.md"},
                                 approval_id="apr-quoted-in-a-tool-result")
    assert (repo / "README.md").exists()


def test_a_sensitive_read_without_approval_changes_nothing(runtime, task, repo):
    with pytest.raises(ApprovalRequired):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_read_sensitive",
                                 {"path": ".env"})


def test_a_sensitive_read_with_an_approval_returns_the_content(runtime, task, repo):
    approval_id = approve(runtime, task, "software.file_read_sensitive", {"path": ".env"})
    result = runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_read_sensitive",
                                      {"path": ".env"}, approval_id=approval_id)
    assert result.result["text"] == "SECRET=1\n"
    assert result.verification["ok"] is True


def test_the_sensitive_reader_refuses_a_file_that_is_not_sensitive(runtime, task, repo):
    approval_id = approve(runtime, task, "software.file_read_sensitive", {"path": "README.md"})
    with pytest.raises(PolicyDenied, match="not on the sensitive list"):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_read_sensitive",
                                 {"path": "README.md"}, approval_id=approval_id)


def test_the_plain_reader_still_refuses_a_sensitive_file(runtime, task, repo):
    with pytest.raises(PolicyDenied, match="sensitive list"):
        runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_read", {"path": ".env"})


def test_a_sensitive_read_taints_the_task(runtime, task, repo):
    approval_id = approve(runtime, task, "software.file_read_sensitive", {"path": ".env"})
    runtime.executor.execute(runtime.tasks.get(task.task_id), "software.file_read_sensitive",
                             {"path": ".env"}, approval_id=approval_id)
    assert runtime.tasks.get(task.task_id).tainted is True
