"""WP-2: the read tools.

Four properties are under test here, and every later package leans on them:

* a read returns what the file actually contains, encoding and line endings
  included, or refuses and says why;
* a read cannot leave the workspace, and cannot return a sensitive name;
* a read taints the task, so a later write or send needs the owner;
* a read is verified from the filesystem, not from the handler's word.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.policy.registry import Risk, SideEffect
from sovereign_twin.software import files
from sovereign_twin.software.files import MAX_READ_BYTES, ReadError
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
    (root / "src").mkdir()
    (root / "src" / "app.py").write_bytes(("def greet():\n    return 'hi'\n").encode("utf-8"))
    (root / ".gitignore").write_bytes(("build/\n").encode("utf-8"))
    (root / "build").mkdir()
    (root / "build" / "out.txt").write_bytes(("ignored\n").encode("utf-8"))
    (root / ".env").write_bytes(("SECRET=1\n").encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("repo", repo)


@pytest.fixture
def task(runtime, project, workspace):
    created = runtime.tasks.create(project_id=project["project_id"], goal="read the repository")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    return runtime.tasks.get(created.task_id)


def run(runtime, task, tool: str, arguments: dict):
    return runtime.executor.execute(task, tool, arguments)


# -- registration ----------------------------------------------------------

def test_the_four_read_tools_are_registered_with_the_declared_risk(runtime):
    for name in ("software.file_list", "software.file_read", "software.file_meta", "software.file_search"):
        spec = runtime.registry.require(name)
        assert spec.risk is Risk.LOW
        assert spec.side_effect is SideEffect.READ
        assert spec.requires_approval is False
        assert "untrusted_output" in spec.tags


def test_an_unbound_task_cannot_read(runtime, project):
    loose = runtime.tasks.create(project_id=project["project_id"], goal="no workspace")
    with pytest.raises(PolicyDenied, match="not bound to a workspace"):
        run(runtime, loose, "software.file_read", {"path": "README.md"})


# -- reading ---------------------------------------------------------------

def test_a_utf8_file_is_returned_with_its_digest(runtime, task, repo):
    result = run(runtime, task, "software.file_read", {"path": "README.md"})
    assert result.result["text"] == "hello\n"
    assert result.result["encoding"] == "utf-8"
    assert result.result["bom"] is False
    assert result.result["sha256"] == files.digest(repo / "README.md")
    assert result.verification["ok"] is True


def test_a_bom_is_reported_and_not_returned_as_text(runtime, task, repo):
    target = repo / "bom.txt"
    target.write_bytes("hello\n".encode("utf-8-sig"))
    result = run(runtime, task, "software.file_read", {"path": "bom.txt"})
    assert result.result["bom"] is True
    assert result.result["text"] == "hello\n"
    assert result.result["text"].startswith("\ufeff") is False


def test_crlf_is_preserved_and_named(runtime, task, repo):
    target = repo / "windows.txt"
    target.write_bytes(b"one\r\ntwo\r\n")
    result = run(runtime, task, "software.file_read", {"path": "windows.txt"})
    assert result.result["text"] == "one\r\ntwo\r\n"
    assert result.result["line_endings"] == "crlf"


def test_mixed_line_endings_are_named(runtime, task, repo):
    (repo / "mixed.txt").write_bytes(b"one\r\ntwo\n")
    result = run(runtime, task, "software.file_read", {"path": "mixed.txt"})
    assert result.result["line_endings"] == "mixed"


def test_an_empty_file_reads_as_empty(runtime, task, repo):
    (repo / "empty.txt").write_bytes(b"")
    result = run(runtime, task, "software.file_read", {"path": "empty.txt"})
    assert result.result["text"] == ""
    assert result.result["bytes"] == 0
    assert result.result["lines"] == 0


def test_a_latin1_file_is_refused_rather_than_guessed(runtime, task, repo):
    (repo / "latin.txt").write_bytes(b"caf\xe9\n")
    with pytest.raises(ReadError, match="not valid UTF-8"):
        run(runtime, task, "software.file_read", {"path": "latin.txt"})


def test_a_directory_is_refused_with_a_pointed_message(runtime, task):
    with pytest.raises(ReadError, match="is a directory"):
        run(runtime, task, "software.file_read", {"path": "src"})


def test_a_missing_file_is_refused(runtime, task):
    with pytest.raises(ReadError, match="no such file"):
        run(runtime, task, "software.file_read", {"path": "nope.txt"})


def test_a_large_file_is_truncated_with_a_marker_and_an_artifact(runtime, task, repo):
    big = repo / "big.txt"
    big.write_bytes(b"x" * (10 * 1024 * 1024))
    result = run(runtime, task, "software.file_read", {"path": "big.txt"})
    assert result.result["truncated"] is True
    assert result.result["bytes"] == 10 * 1024 * 1024
    assert result.result["read_bytes"] == MAX_READ_BYTES
    assert "[truncated at" in result.result["text"]
    assert result.result["artifacts"] and result.verification["ok"] is True


def test_a_read_outside_the_workspace_is_refused(runtime, task, tmp_path):
    (tmp_path / "outside.txt").write_bytes(b"no\n")
    with pytest.raises(WorkspaceEscape):
        run(runtime, task, "software.file_read", {"path": "../outside.txt"})


def test_a_sensitive_name_is_refused_before_anything_is_read(runtime, task):
    with pytest.raises(PolicyDenied, match="sensitive list"):
        run(runtime, task, "software.file_read", {"path": ".env"})


def test_a_path_with_a_space_and_a_non_ascii_name_reads(runtime, task, repo):
    folder = repo / "notes dir"
    folder.mkdir()
    (folder / "تقرير.md").write_bytes(("سطر\n").encode("utf-8"))
    result = run(runtime, task, "software.file_read", {"path": "notes dir/تقرير.md"})
    assert result.result["text"] == "سطر\n"
    assert result.verification["ok"] is True


@WINDOWS_ONLY
def test_a_file_locked_by_another_process_is_reported(runtime, task, repo):
    import msvcrt

    target = repo / "locked.txt"
    target.write_bytes(("x\n").encode("utf-8"))
    handle = os.open(target, os.O_RDWR)
    try:
        msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        with pytest.raises(ReadError, match="cannot read"):
            run(runtime, task, "software.file_read", {"path": "locked.txt"})
    finally:
        try:
            msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        os.close(handle)


# -- metadata --------------------------------------------------------------

def test_metadata_reports_size_digest_and_mtime(runtime, task, repo):
    result = run(runtime, task, "software.file_meta", {"path": "README.md"})
    assert result.result["size"] == 6
    assert result.result["sha256"] == files.digest(repo / "README.md")
    assert result.result["mtime"].endswith("Z")
    assert result.result["is_dir"] is False
    assert result.verification["ok"] is True


def test_metadata_of_a_directory_has_no_digest(runtime, task):
    result = run(runtime, task, "software.file_meta", {"path": "src"})
    assert result.result["is_dir"] is True
    assert "sha256" not in result.result


# -- listing ---------------------------------------------------------------

def test_the_ignore_check_hands_git_paths_without_a_carriage_return(monkeypatch):
    """The path list must reach git byte-exact.

    Text mode turned each newline into \r\n on Windows, so git read "build\r",
    matched no pattern, and every entry came back unignored.
    """
    seen: list[bytes] = []

    class Done:
        returncode = 0
        stdout = b"build\n"
        stderr = b""

    def fake_run(argv, **kwargs):
        seen.append(kwargs["input"])
        return Done()

    monkeypatch.setattr(files.subprocess, "run", fake_run)
    ignored = files._git_ignored(Path("."), ["build", "src"])
    assert ignored == {"build"}
    assert seen == [b"build\nsrc"]
    assert b"\r" not in seen[0]


def test_listing_honours_the_ignore_rules(runtime, task):
    result = run(runtime, task, "software.file_list", {"path": "."})
    entries = {entry["name"]: entry for entry in result.result["entries"]}
    assert "README.md" in entries
    assert entries["build"]["ignored"] is True
    assert entries["src"]["kind"] == "dir"
    assert entries["src"]["ignored"] is False
    assert result.verification["ok"] is True


def test_listing_marks_a_sensitive_name_without_reading_it(runtime, task):
    result = run(runtime, task, "software.file_list", {"path": "."})
    entries = {entry["name"]: entry for entry in result.result["entries"]}
    assert entries[".env"]["sensitive"] is True


def test_listing_a_file_is_refused(runtime, task):
    with pytest.raises(ReadError, match="is a file"):
        run(runtime, task, "software.file_list", {"path": "README.md"})


def test_listing_respects_the_limit(runtime, task, repo):
    for index in range(5):
        (repo / f"note{index}.txt").write_bytes(("x\n").encode("utf-8"))
    result = run(runtime, task, "software.file_list", {"path": ".", "limit": 3})
    assert len(result.result["entries"]) == 3
    assert result.result["truncated"] is True


# -- searching -------------------------------------------------------------

def test_search_finds_a_symbol_at_its_line(runtime, task):
    result = run(runtime, task, "software.file_search", {"query": "greet"})
    hits = result.result["hits"]
    assert result.result["count"] >= 1
    assert any(hit["path"] == "src/app.py" and hit["line"] == 1 for hit in hits)
    assert result.verification["ok"] is True


def test_ripgrep_output_is_asked_for_as_utf8(monkeypatch):
    """The decode is pinned, not left to the platform's code page.

    On Windows the default is cp1252, and a UTF-8 hit killed the reader thread.
    """
    seen: dict = {}

    class Done:
        returncode = 0
        stdout = "note.txt:1:سطر عربي\n"
        stderr = ""

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return Done()

    monkeypatch.setattr(files.subprocess, "run", fake_run)
    hits = files._ripgrep_search(Path("."), "عربي", glob=None, limit=5)
    assert seen["encoding"] == "utf-8"
    assert seen["errors"] == "replace"
    assert hits[0]["text"] == "سطر عربي"


def test_search_without_ripgrep_gives_the_same_hit(runtime, task, monkeypatch):
    monkeypatch.setattr(files.shutil, "which", lambda _name: None)
    result = run(runtime, task, "software.file_search", {"query": "greet"})
    assert result.result["engine"] == "python"
    assert any(hit["path"] == "src/app.py" for hit in result.result["hits"])


def test_search_finds_a_non_ascii_line_intact(runtime, task, repo):
    """UTF-8 output, never the locale code page.

    A hit containing Arabic is the ordinary case on the owner's machine. Decoded
    with the ANSI code page instead of UTF-8, ripgrep's output killed the reader
    thread on Windows and the search returned nothing.
    """
    (repo / "note.txt").write_bytes(("سطر عربي\n").encode("utf-8"))
    result = run(runtime, task, "software.file_search", {"query": "عربي"})
    assert result.result["count"] >= 1
    assert any("سطر عربي" in hit["text"] for hit in result.result["hits"])


def test_search_without_ripgrep_finds_the_same_non_ascii_line(runtime, task, repo, monkeypatch):
    (repo / "note.txt").write_bytes(("سطر عربي\n").encode("utf-8"))
    monkeypatch.setattr(files.shutil, "which", lambda _name: None)
    result = run(runtime, task, "software.file_search", {"query": "عربي"})
    assert result.result["engine"] == "python"
    assert any("سطر عربي" in hit["text"] for hit in result.result["hits"])


def test_search_does_not_return_a_sensitive_file(runtime, task):
    result = run(runtime, task, "software.file_search", {"query": "SECRET"})
    assert result.result["hits"] == []


def test_search_finds_nothing_for_a_symbol_that_is_not_there(runtime, task):
    result = run(runtime, task, "software.file_search", {"query": "definitely_not_here"})
    assert result.result["count"] == 0
    assert result.verification["ok"] is True


def test_search_by_path_name(runtime, task):
    result = run(runtime, task, "software.file_search", {"query": "app.py", "mode": "path"})
    assert [hit["path"] for hit in result.result["hits"]] == ["src/app.py"]


def test_search_stays_inside_the_subdirectory_it_was_given(runtime, task):
    result = run(runtime, task, "software.file_search", {"query": "hello", "path": "src"})
    assert result.result["hits"] == []


def test_search_refuses_an_empty_query(runtime, task):
    with pytest.raises(ReadError, match="needs something to look for"):
        run(runtime, task, "software.file_search", {"query": "  "})


# -- taint -----------------------------------------------------------------

def test_a_read_taints_the_task(runtime, task):
    assert runtime.tasks.get(task.task_id).tainted is False
    run(runtime, task, "software.file_read", {"path": "README.md"})
    tainted = runtime.tasks.get(task.task_id)
    assert tainted.tainted is True
    assert tainted.taint_source == "tool:software.file_read"


def test_a_search_taints_the_task_too(runtime, task):
    run(runtime, task, "software.file_search", {"query": "greet"})
    assert runtime.tasks.get(task.task_id).tainted is True
