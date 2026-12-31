"""WP-1: the workspace boundary and the trust model.

Two properties are under test, and they are the two every later package trusts:

* a path is either inside the workspace or refused, and the refusal names why;
* code execution needs a trusted workspace or a grant naming the commit, and a
  grant lapses when the head moves.

Nothing here needs Windows except the cases marked `windows`, which are
skipped elsewhere and run on the owner's machine.
"""

from __future__ import annotations

import dataclasses
import os
import subprocess
from pathlib import Path

import pytest

from sovereign_twin.config import Settings
from sovereign_twin.errors import ConfigurationError, PolicyDenied
from sovereign_twin.software.config import WorkspaceSettings
from sovereign_twin.software.workspace import (
    TRUSTED,
    UNTRUSTED,
    WorkspaceError,
    WorkspaceEscape,
    WorkspaceService,
)

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="Windows path rules")


# -- helpers ---------------------------------------------------------------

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
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    git(root, "remote", "add", "origin", "https://example.invalid/owner/repo.git")
    return root


@pytest.fixture
def plain_dir(tmp_path) -> Path:
    root = tmp_path / "plain"
    root.mkdir()
    (root / "notes.txt").write_text("x\n", encoding="utf-8")
    return root


@pytest.fixture
def workspace(runtime, repo):
    return runtime.workspaces.open("sovereign-twin-2", repo)


# -- the boundary ----------------------------------------------------------

def test_a_relative_path_inside_the_root_resolves(runtime, workspace):
    resolved = runtime.workspaces.resolve(workspace.workspace_id, "src/app.py")
    assert resolved == Path(workspace.root) / "src" / "app.py"
    assert resolved.is_file()


def test_an_absolute_path_inside_the_root_resolves(runtime, workspace):
    target = Path(workspace.root) / "README.md"
    assert runtime.workspaces.resolve(workspace.workspace_id, target) == target


def test_the_root_itself_resolves(runtime, workspace):
    assert runtime.workspaces.resolve(workspace.workspace_id, ".") == Path(workspace.root)


def test_a_file_that_does_not_exist_yet_resolves(runtime, workspace):
    # file_write needs to resolve a name before it exists.
    resolved = runtime.workspaces.resolve(workspace.workspace_id, "src/new_module.py")
    assert resolved == Path(workspace.root) / "src" / "new_module.py"


def test_a_parent_escape_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="outside the workspace root"):
        runtime.workspaces.resolve(workspace.workspace_id, "../outside.txt")


def test_a_deep_parent_escape_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="outside the workspace root"):
        runtime.workspaces.resolve(workspace.workspace_id, "src/../../outside.txt")


def test_an_absolute_path_outside_the_root_is_refused(runtime, workspace, tmp_path):
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("no\n", encoding="utf-8")
    with pytest.raises(WorkspaceEscape, match="outside the workspace root"):
        runtime.workspaces.resolve(workspace.workspace_id, outside)


def test_a_unc_path_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="UNC and extended-length"):
        runtime.workspaces.resolve(workspace.workspace_id, r"\\server\share\file.txt")


def test_an_extended_length_prefix_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="UNC and extended-length"):
        runtime.workspaces.resolve(workspace.workspace_id, r"\\?\C:\Windows\win.ini")


def test_a_reserved_device_name_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="reserved device name"):
        runtime.workspaces.resolve(workspace.workspace_id, "CON")


def test_a_reserved_name_with_an_extension_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="reserved device name"):
        runtime.workspaces.resolve(workspace.workspace_id, "nul.txt")


def test_a_component_ending_in_a_dot_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="ending in a dot or space"):
        runtime.workspaces.resolve(workspace.workspace_id, "src/app.py.")


def test_a_component_ending_in_a_space_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="ending in a dot or space"):
        runtime.workspaces.resolve(workspace.workspace_id, "src/app.py ")


def test_a_symlink_that_leaves_the_root_is_refused(runtime, workspace, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    link = Path(workspace.root) / "link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("this filesystem cannot create symlinks")
    before = sorted(p.name for p in Path(workspace.root).iterdir())
    with pytest.raises(WorkspaceEscape, match="symlink or reparse point"):
        runtime.workspaces.resolve(workspace.workspace_id, "link.txt")
    # The refusal has no side effect: the target is untouched and nothing was written.
    assert outside.read_text(encoding="utf-8") == "secret\n"
    assert sorted(p.name for p in Path(workspace.root).iterdir()) == before


def test_a_parent_step_that_stays_inside_the_root_resolves(runtime, workspace):
    # '..' is collapsed lexically, so it is refused only when it leaves the root.
    assert runtime.workspaces.resolve(
        workspace.workspace_id, "src/../README.md"
    ) == Path(workspace.root) / "README.md"


def test_the_resolved_path_is_the_canonical_one(runtime, workspace):
    resolved = runtime.workspaces.resolve(workspace.workspace_id, "src/./../src/app.py")
    assert resolved == Path(os.path.realpath(Path(workspace.root) / "src" / "app.py"))


def test_a_path_below_a_file_is_refused(runtime, workspace):
    # A typed refusal, not an ENOTDIR from deep inside the open.
    with pytest.raises(WorkspaceEscape, match="is a file, not a directory"):
        runtime.workspaces.resolve(workspace.workspace_id, "README.md/child.txt")


def test_a_lowercase_reserved_name_is_refused(runtime, workspace):
    # Windows device names are case-insensitive; so is the check.
    with pytest.raises(WorkspaceEscape, match="reserved device name"):
        runtime.workspaces.resolve(workspace.workspace_id, "con")


def test_a_symlink_inside_the_root_is_refused_too(runtime, workspace):
    # A link is not the file the caller named, even when it stays inside.
    target = Path(workspace.root) / "README.md"
    link = Path(workspace.root) / "alias.md"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("this filesystem cannot create symlinks")
    with pytest.raises(WorkspaceEscape, match="symlink or reparse point"):
        runtime.workspaces.resolve(workspace.workspace_id, "alias.md")


@WINDOWS_ONLY
def test_a_drive_relative_path_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="drive-relative"):
        runtime.workspaces.resolve(workspace.workspace_id, "C:app.py")


@WINDOWS_ONLY
def test_an_alternate_data_stream_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="alternate data stream"):
        runtime.workspaces.resolve(workspace.workspace_id, "src/app.py:hidden")


@WINDOWS_ONLY
def test_a_path_beyond_the_windows_limit_is_refused(runtime, workspace):
    deep = "/".join(["d" * 40] * 8) + "/file.txt"
    with pytest.raises(WorkspaceEscape, match="longer than"):
        runtime.workspaces.resolve(workspace.workspace_id, deep)



@WINDOWS_ONLY
def test_a_junction_is_refused(runtime, workspace, tmp_path):
    # A junction is not a symlink, and resolve() refuses it by file attribute.
    outside = tmp_path / "outside_dir"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret\n", encoding="utf-8")
    junction = Path(workspace.root) / "junction"
    done = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(outside)],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace",
    )
    if done.returncode != 0:
        pytest.skip(f"this machine cannot create a junction: {done.stdout.strip()}")
    with pytest.raises(WorkspaceEscape, match="symlink or reparse point"):
        runtime.workspaces.resolve(workspace.workspace_id, "junction/secret.txt")
    assert (outside / "secret.txt").read_text(encoding="utf-8") == "secret\n"


@WINDOWS_ONLY
def test_a_case_variant_stays_inside_the_root(runtime, workspace):
    resolved = runtime.workspaces.resolve(workspace.workspace_id, "readme.md")
    assert resolved.parent == Path(workspace.root)


@WINDOWS_ONLY
def test_an_eight_dot_three_alias_stays_inside_the_root(runtime, workspace):
    import ctypes

    target = Path(workspace.root) / "a_long_file_name_for_short_name_generation.txt"
    target.write_text("x\n", encoding="utf-8")
    buffer = ctypes.create_unicode_buffer(260)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(target), buffer, 260)
    if not length or buffer.value.lower() == str(target).lower():
        pytest.skip("this volume does not generate 8.3 names")
    resolved = runtime.workspaces.resolve(workspace.workspace_id, Path(buffer.value).name)
    assert resolved.parent == Path(workspace.root)


def test_an_empty_path_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="empty path"):
        runtime.workspaces.resolve(workspace.workspace_id, "   ")


def test_a_nul_byte_is_refused(runtime, workspace):
    with pytest.raises(WorkspaceEscape, match="NUL byte"):
        runtime.workspaces.resolve(workspace.workspace_id, "src/app.py\x00.txt")


# -- opening a workspace ---------------------------------------------------

def test_opening_a_repository_records_what_git_says(runtime, repo):
    workspace = runtime.workspaces.open("repo", repo)
    assert workspace.kind == "git"
    assert workspace.remote == "https://example.invalid/owner/repo.git"
    assert workspace.default_branch == "main"
    assert workspace.root == str(repo.resolve())
    assert runtime.workspaces.head(workspace.workspace_id) == git(repo, "rev-parse", "HEAD")


def test_opening_a_plain_directory_is_marked_plain(runtime, plain_dir):
    workspace = runtime.workspaces.open("notes", plain_dir)
    assert workspace.kind == "plain"
    assert workspace.remote is None
    assert runtime.workspaces.head(workspace.workspace_id) is None


def test_a_second_workspace_on_the_same_root_is_refused(runtime, repo):
    runtime.workspaces.open("first", repo)
    with pytest.raises(WorkspaceError, match="already open"):
        runtime.workspaces.open("second", repo)


def test_a_root_that_is_not_a_directory_is_refused(runtime, tmp_path):
    with pytest.raises(WorkspaceError, match="not a directory"):
        runtime.workspaces.open("missing", tmp_path / "nope")


def test_the_configured_roots_are_enforced(runtime, repo, tmp_path):
    elsewhere = tmp_path / "allowed"
    elsewhere.mkdir()
    service = WorkspaceService(runtime.db, runtime.ledger, allowed_roots=[elsewhere])
    with pytest.raises(PolicyDenied, match="outside the configured workspace roots"):
        service.open("repo", repo)


# -- trust -----------------------------------------------------------------

def test_a_new_workspace_is_untrusted(workspace):
    assert workspace.trust == UNTRUSTED


def test_trusting_a_workspace_is_recorded(runtime, workspace):
    before = len(runtime.ledger.events(types=["workspace.trusted"]))
    trusted = runtime.workspaces.trust(workspace.workspace_id)
    assert trusted.trust == TRUSTED
    events = runtime.ledger.events(types=["workspace.trusted"])
    assert len(events) == before + 1
    assert events[-1].payload["workspace_id"] == workspace.workspace_id


def test_a_trusted_workspace_may_run_code(runtime, workspace):
    runtime.workspaces.trust(workspace.workspace_id)
    allowed, reason = runtime.workspaces.code_execution_allowed(workspace.workspace_id)
    assert allowed is True
    assert "trusted" in reason
    runtime.workspaces.require_code_execution(workspace.workspace_id, tool_name="software.test_run")


def test_an_untrusted_workspace_is_refused_with_the_documented_message(runtime, workspace):
    allowed, reason = runtime.workspaces.code_execution_allowed(workspace.workspace_id)
    assert allowed is False
    assert reason == "code execution on an untrusted workspace"


def test_require_code_execution_raises_a_policy_denial(runtime, workspace):
    with pytest.raises(PolicyDenied, match="code execution on an untrusted workspace"):
        runtime.workspaces.require_code_execution(workspace.workspace_id, tool_name="software.command_run")


def test_a_grant_for_the_current_head_allows_code(runtime, workspace, repo):
    head = git(repo, "rev-parse", "HEAD")
    runtime.workspaces.grant_code_execution(workspace.workspace_id, head)
    allowed, reason = runtime.workspaces.code_execution_allowed(workspace.workspace_id)
    assert allowed is True
    assert head[:12] in reason


def test_a_grant_must_name_the_current_head(runtime, workspace):
    with pytest.raises(WorkspaceError, match="must name the current head"):
        runtime.workspaces.grant_code_execution(workspace.workspace_id, "0" * 40)


def test_a_grant_lapses_when_the_head_moves(runtime, workspace, repo):
    runtime.workspaces.grant_code_execution(workspace.workspace_id, git(repo, "rev-parse", "HEAD"))
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "second")
    allowed, reason = runtime.workspaces.code_execution_allowed(workspace.workspace_id)
    assert allowed is False
    assert "lapsed" in reason


def test_a_grant_is_refused_on_a_plain_directory(runtime, plain_dir):
    workspace = runtime.workspaces.open("notes", plain_dir)
    with pytest.raises(WorkspaceError, match="not a repository"):
        runtime.workspaces.grant_code_execution(workspace.workspace_id, "0" * 40)


def test_no_registered_tool_can_change_trust_or_grant_it(runtime, workspace):
    # The decision belongs to the owner's path, so no tool surface exists for it.
    # The software tool list is pinned rather than merely filtered: a later
    # package that registers a tool has to change this line deliberately, and a
    # tool that could trust a workspace or grant code execution has to fail it.
    names = runtime.registry.names()
    assert [n for n in names if n.startswith("software.")] == [
        "software.command_run", "software.command_shell", "software.file_delete", "software.file_edit",
        "software.file_list",
        "software.file_meta",
        "software.file_patch", "software.file_read", "software.file_read_sensitive",
        "software.file_search", "software.file_write", "software.git_apply", "software.git_branch",
        "software.git_branch_create", "software.git_commit", "software.git_diff", "software.git_log",
        "software.git_stage", "software.git_status", "software.git_switch",
        "software.openhands_task", "software.repo_map", "software.test_run",
    ]
    assert not [n for n in names if "workspace" in n or "trust" in n or "grant" in n]


# -- configuration ---------------------------------------------------------

def test_no_configured_roots_means_no_restriction():
    # A single-user machine names the root it wants; the runtime records it.
    assert WorkspaceSettings.from_env({}).roots == ()


def test_configured_roots_are_resolved_and_relative_ones_use_the_base(tmp_path):
    first = tmp_path / "one"
    second = tmp_path / "two"
    first.mkdir()
    second.mkdir()
    settings = WorkspaceSettings.from_env(
        {"ST_WORKSPACE_ROOTS": f"{first}, two"}, base=tmp_path
    )
    assert settings.roots == (Path(os.path.realpath(first)), Path(os.path.realpath(second)))


def test_a_configured_root_that_is_not_there_is_a_configuration_error(tmp_path):
    with pytest.raises(ConfigurationError, match="does not exist"):
        WorkspaceSettings.from_env({"ST_WORKSPACE_ROOTS": str(tmp_path / "nope")})


def test_the_phase0_settings_stay_out_of_the_workspace_configuration():
    # The workspace roots are their own object, so enabling them cannot change
    # what an existing Phase 0 deployment means.
    assert "workspace_roots" not in {f.name for f in dataclasses.fields(Settings)}


# -- task binding ----------------------------------------------------------

def test_a_task_can_be_bound_to_a_workspace(runtime, project, workspace):
    task = runtime.tasks.create(project_id=project["project_id"], goal="bind me")
    runtime.tasks.bind_workspace(task.task_id, workspace.workspace_id)
    bound = runtime.tasks.workspace_for_task(task.task_id)
    assert bound == workspace.workspace_id
    assert runtime.ledger.events(types=["task.workspace_bound"])


def test_binding_to_an_unknown_workspace_is_refused(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="bind me")
    with pytest.raises(WorkspaceError, match="unknown workspace"):
        runtime.tasks.bind_workspace(task.task_id, "wsp-does-not-exist")


def test_a_task_without_a_workspace_returns_none(runtime, project):
    task = runtime.tasks.create(project_id=project["project_id"], goal="no workspace")
    assert runtime.tasks.workspace_for_task(task.task_id) is None


# -- what a description must say -------------------------------------------

def test_the_description_says_there_is_no_sandbox(runtime, workspace):
    described = runtime.workspaces.describe(workspace.workspace_id)
    assert described["sandbox"] == "none"
    assert described["trust"] == UNTRUSTED
    assert described["code_execution_allowed"] is False
    assert described["head"] == git(Path(workspace.root), "rev-parse", "HEAD")
