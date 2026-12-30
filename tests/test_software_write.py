"""WP-3: the write and edit tools.

The properties under test: a write lands completely or not at all, a file that
changed since it was read is never overwritten, encoding and line endings and
mode survive an edit, and the tools refuse the places a tool must not write.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from sovereign_twin.errors import ApprovalRequired, PolicyDenied
from sovereign_twin.policy.registry import Risk, SideEffect
from sovereign_twin.software import files
from sovereign_twin.software.files import EditRefused, ReadError, WriteConflict
from sovereign_twin.software.workspace import WorkspaceEscape

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="Windows path rules")
#: NTFS stores no POSIX permission bits: chmod there only toggles the read-only
#: attribute, and stat reports 0o666 for a writable file however it was chmodded.
POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="NTFS has no POSIX mode bits")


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
    (root / ".env").write_bytes(("SECRET=1\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("repo", repo)


@pytest.fixture
def task(runtime, project, workspace):
    created = runtime.tasks.create(project_id=project["project_id"], goal="write")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def run(runtime, task, tool: str, arguments: dict):
    return runtime.executor.execute(task, tool, arguments)


def digest_of(repo: Path, name: str) -> str:
    return files.digest(repo / name)


# -- registration ----------------------------------------------------------

def test_the_write_tools_are_registered_as_writes(runtime):
    for name in ("software.file_write", "software.file_edit", "software.file_patch"):
        spec = runtime.registry.require(name)
        assert spec.risk is Risk.LOW
        assert spec.side_effect is SideEffect.WRITE
        assert spec.requires_approval is False


# -- writing ---------------------------------------------------------------

def test_a_new_file_is_created_and_verified(runtime, task, repo):
    result = run(runtime, task, "software.file_write", {"path": "notes.txt", "text": "one\ntwo\n"})
    assert result.result["created"] is True
    assert result.result["before_sha256"] is None
    assert (repo / "notes.txt").read_text(encoding="utf-8") == "one\ntwo\n"
    assert result.verification["ok"] is True


def test_an_overwrite_with_the_current_digest_lands(runtime, task, repo):
    before = digest_of(repo, "README.md")
    result = run(runtime, task, "software.file_write",
                 {"path": "README.md", "text": "hello again\n", "base_sha256": before})
    assert result.result["before_sha256"] == before
    assert (repo / "README.md").read_text(encoding="utf-8") == "hello again\n"
    assert result.result["after_sha256"] != before


def test_an_overwrite_with_a_stale_digest_is_refused_and_the_file_kept(runtime, task, repo):
    before = digest_of(repo, "README.md")
    (repo / "README.md").write_bytes(("someone else's work\n").encode("utf-8"))
    with pytest.raises(WriteConflict, match="changed since it was read"):
        run(runtime, task, "software.file_write",
            {"path": "README.md", "text": "mine\n", "base_sha256": before})
    assert (repo / "README.md").read_text(encoding="utf-8") == "someone else's work\n"


def test_an_overwrite_without_a_digest_is_refused(runtime, task, repo):
    with pytest.raises(WriteConflict, match="must carry the digest"):
        run(runtime, task, "software.file_write", {"path": "README.md", "text": "x\n"})
    assert (repo / "README.md").read_text(encoding="utf-8") == "hello\n"


def test_a_crlf_file_stays_crlf_after_an_edit(runtime, task, repo):
    (repo / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    before = digest_of(repo, "win.txt")
    run(runtime, task, "software.file_edit",
        {"path": "win.txt", "operation": "replace", "old": "two", "new": "three",
         "base_sha256": before})
    assert (repo / "win.txt").read_bytes() == b"one\r\nthree\r\n"


def test_an_overwrite_keeps_a_crlf_file_crlf(runtime, task, repo):
    (repo / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    result = run(runtime, task, "software.file_write",
                 {"path": "win.txt", "text": "one\ntwo\nthree\n",
                  "base_sha256": digest_of(repo, "win.txt")})
    assert result.result["line_endings"] == "crlf"
    assert (repo / "win.txt").read_bytes() == b"one\r\ntwo\r\nthree\r\n"


def test_a_multi_line_replace_matches_a_crlf_file(runtime, task, repo):
    (repo / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    run(runtime, task, "software.file_edit",
        {"path": "win.txt", "operation": "replace", "old": "one\ntwo", "new": "one\nthree",
         "base_sha256": digest_of(repo, "win.txt")})
    assert (repo / "win.txt").read_bytes() == b"one\r\nthree\r\n"


def test_a_patch_keeps_a_crlf_file_crlf(runtime, task, repo):
    (repo / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    patch = "--- a/win.txt\n+++ b/win.txt\n@@ -1,2 +1,2 @@\n one\n-two\n+three\n"
    result = run(runtime, task, "software.file_patch",
                 {"path": "win.txt", "patch": patch,
                  "base_sha256": digest_of(repo, "win.txt")})
    assert result.result["line_endings"] == "crlf"
    assert (repo / "win.txt").read_bytes() == b"one\r\nthree\r\n"


def test_a_bom_survives_an_edit(runtime, task, repo):
    target = repo / "bom.txt"
    target.write_bytes("alpha\n".encode("utf-8-sig"))
    run(runtime, task, "software.file_edit",
        {"path": "bom.txt", "operation": "replace", "old": "alpha", "new": "beta",
         "base_sha256": files.digest(target)})
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8-sig") == "beta\n"


def test_no_trailing_newline_is_added(runtime, task, repo):
    (repo / "bare.txt").write_bytes(b"no newline")
    run(runtime, task, "software.file_edit",
        {"path": "bare.txt", "operation": "replace", "old": "newline", "new": "newline here",
         "base_sha256": files.digest(repo / "bare.txt")})
    assert (repo / "bare.txt").read_text(encoding="utf-8") == "no newline here"


def test_a_write_that_fails_before_the_rename_leaves_the_old_file(runtime, task, repo, monkeypatch):
    """Killed mid-write, the file is the old one, not half of the new one."""
    from sovereign_twin.software import atomic

    def refuse(source, destination):
        raise OSError("the volume went away")

    monkeypatch.setattr(atomic.os, "replace", refuse)
    before = digest_of(repo, "README.md")
    with pytest.raises(Exception):
        run(runtime, task, "software.file_write",
            {"path": "README.md", "text": "new\n", "base_sha256": before})
    assert (repo / "README.md").read_bytes() == b"hello\n"
    assert list(repo.glob(".st-write-*")) == [], "the temporary file must be cleaned up"


def test_an_edit_leaves_the_files_mode_as_it_found_it(runtime, task, repo):
    # The invariant that holds on every platform: a write does not change the
    # mode the file already had. On Windows that is the read-only attribute.
    target = repo / "run.sh"
    target.write_bytes(b"#!/bin/sh\n")
    before = oct(target.stat().st_mode & 0o777)
    run(runtime, task, "software.file_edit",
        {"path": "run.sh", "operation": "replace", "old": "sh", "new": "bash",
         "base_sha256": files.digest(target)})
    assert oct(target.stat().st_mode & 0o777) == before


@POSIX_ONLY
def test_the_posix_mode_bits_are_preserved(runtime, task, repo):
    target = repo / "run.sh"
    target.write_bytes(b"#!/bin/sh\n")
    target.chmod(0o755)
    result = run(runtime, task, "software.file_edit",
                 {"path": "run.sh", "operation": "replace", "old": "sh", "new": "bash",
                  "base_sha256": files.digest(target)})
    assert result.result["mode"] == "0o755"
    assert oct(target.stat().st_mode & 0o777) == "0o755"


# -- editing ---------------------------------------------------------------

def test_replace_refuses_a_string_that_appears_twice(runtime, task, repo):
    (repo / "twice.txt").write_bytes(("same\nsame\n").encode("utf-8"))
    with pytest.raises(EditRefused, match="appears 2 times"):
        run(runtime, task, "software.file_edit",
            {"path": "twice.txt", "operation": "replace", "old": "same", "new": "other",
             "base_sha256": files.digest(repo / "twice.txt")})
    assert (repo / "twice.txt").read_text(encoding="utf-8") == "same\nsame\n"


def test_replace_refuses_a_string_that_is_not_there(runtime, task, repo):
    with pytest.raises(EditRefused, match="does not appear"):
        run(runtime, task, "software.file_edit",
            {"path": "README.md", "operation": "replace", "old": "absent", "new": "x",
             "base_sha256": digest_of(repo, "README.md")})


def test_insert_places_a_line_and_keeps_the_rest(runtime, task, repo):
    result = run(runtime, task, "software.file_edit",
                 {"path": "src/app.py", "operation": "insert", "line": 1, "text": "# header",
                  "base_sha256": digest_of(repo, "src/app.py")})
    assert result.result["operation"] == "insert"
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("# header\ndef greet")


def test_insert_outside_the_file_is_refused(runtime, task, repo):
    with pytest.raises(EditRefused, match="outside"):
        run(runtime, task, "software.file_edit",
            {"path": "README.md", "operation": "insert", "line": 99, "text": "x",
             "base_sha256": digest_of(repo, "README.md")})


def test_an_edit_with_a_stale_digest_is_refused(runtime, task, repo):
    stale = digest_of(repo, "README.md")
    (repo / "README.md").write_bytes(("changed\n").encode("utf-8"))
    with pytest.raises(WriteConflict, match="changed since it was read"):
        run(runtime, task, "software.file_edit",
            {"path": "README.md", "operation": "replace", "old": "changed", "new": "x",
             "base_sha256": stale})


# -- patching --------------------------------------------------------------

def test_a_patch_applies(runtime, task, repo):
    before = digest_of(repo, "src/app.py")
    patch = (
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -1,2 +1,3 @@\n"
        " def greet():\n"
        "-    return 'hi'\n"
        "+    return 'hello'\n"
        "+    # greeted\n"
    )
    result = run(runtime, task, "software.file_patch",
                 {"path": "src/app.py", "patch": patch, "base_sha256": before})
    assert result.result["hunks"] == 1
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == (
        "def greet():\n    return 'hello'\n    # greeted\n"
    )
    assert result.verification["ok"] is True


def test_a_patch_whose_context_does_not_match_is_refused(runtime, task, repo):
    before = digest_of(repo, "src/app.py")
    patch = "@@ -1,2 +1,2 @@\n def other():\n-    return 'hi'\n+    return 'no'\n"
    with pytest.raises(EditRefused, match="does not match"):
        run(runtime, task, "software.file_patch",
            {"path": "src/app.py", "patch": patch, "base_sha256": before})
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == "def greet():\n    return 'hi'\n"


def test_a_patch_with_no_hunks_is_refused(runtime, task, repo):
    with pytest.raises(EditRefused, match="no hunks"):
        run(runtime, task, "software.file_patch",
            {"path": "README.md", "patch": "--- a\n+++ b\n", "base_sha256": digest_of(repo, "README.md")})


# -- refusals --------------------------------------------------------------

def test_writing_inside_dot_git_is_refused(runtime, task):
    with pytest.raises(PolicyDenied, match="inside .git"):
        run(runtime, task, "software.file_write", {"path": ".git/config", "text": "x\n"})


def test_writing_a_sensitive_name_is_refused(runtime, task):
    with pytest.raises(PolicyDenied, match="sensitive list"):
        run(runtime, task, "software.file_write", {"path": ".env", "text": "SECRET=2\n"})


def test_writing_outside_the_workspace_is_refused(runtime, task, tmp_path):
    with pytest.raises(WorkspaceEscape):
        run(runtime, task, "software.file_write", {"path": "../escape.txt", "text": "x\n"})
    assert not (tmp_path / "escape.txt").exists()


def test_an_unbound_task_cannot_write(runtime, project):
    loose = runtime.tasks.create(project_id=project["project_id"], goal="no workspace")
    with pytest.raises(PolicyDenied, match="not bound to a workspace"):
        run(runtime, loose, "software.file_write", {"path": "x.txt", "text": "x\n"})


def test_a_tainted_task_needs_an_approval_before_it_writes(runtime, task, repo):
    # Reading is enough to taint: after that, a write is not a routine action.
    run(runtime, task, "software.file_read", {"path": "README.md"})
    with pytest.raises(ApprovalRequired):
        run(runtime, runtime.tasks.get(task.task_id), "software.file_write",
            {"path": "notes.txt", "text": "x\n"})
    assert not (repo / "notes.txt").exists()


# -- integration -----------------------------------------------------------

def test_an_edit_shows_up_as_exactly_one_change_in_git(runtime, task, repo):
    before = digest_of(repo, "README.md")
    run(runtime, task, "software.file_edit",
        {"path": "README.md", "operation": "replace", "old": "hello", "new": "goodbye",
         "base_sha256": before})
    changed = [line.strip() for line in git(repo, "status", "--porcelain").splitlines()]
    assert changed == ["M README.md"]
    diff = git(repo, "diff", "--", "README.md")
    assert "+goodbye" in diff and "-hello" in diff
    assert len([line for line in diff.splitlines() if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]) == 2


@WINDOWS_ONLY
def test_a_read_only_file_is_refused_on_windows(runtime, task, repo):
    target = repo / "readonly.txt"
    target.write_bytes(("x\n").encode("utf-8"))
    target.chmod(0o444)
    with pytest.raises((WriteConflict, ReadError, OSError)):
        run(runtime, task, "software.file_edit",
            {"path": "readonly.txt", "operation": "replace", "old": "x", "new": "y",
             "base_sha256": files.digest(target)})


@WINDOWS_ONLY
def test_a_path_beyond_the_windows_limit_is_refused_before_writing(runtime, task):
    deep = "/".join(["d" * 40] * 8) + "/file.txt"
    with pytest.raises(WorkspaceEscape, match="longer than"):
        run(runtime, task, "software.file_write", {"path": deep, "text": "x\n"})
