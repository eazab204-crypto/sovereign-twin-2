"""FIX-1: git is classified by parsing its command line, not by reading argv[1].

git accepts global options before the subcommand, so ``git -C <repo> push``
reached push while argv[1] read as ``-C``. These tests pin the parser, the
refusal of every writing or remote form, and the fact that a refused command
never reaches process creation.
"""

from __future__ import annotations

import subprocess

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.software import commands as command_runner
from sovereign_twin.software.policy import inspect_command


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    done = subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr
    return root


DENIED = [
    ("direct push", ["git", "push"]),
    ("push with a remote and ref", ["git", "push", "origin", "main"]),
    ("push behind -C", ["git", "-C", "{repo}", "push", "origin", "main"]),
    ("push behind -c", ["git", "-c", "core.sshCommand=echo", "push"]),
    ("push behind several globals", ["git", "-C", "{repo}", "-c", "core.pager=echo", "--no-pager", "push"]),
    ("push behind --git-dir", ["git", "--git-dir", "{repo}/.git", "push"]),
    ("push behind an attached -C", ["git", "-C{repo}", "push"]),
    ("merge", ["git", "merge", "feature"]),
    ("merge behind -C", ["git", "-C", "{repo}", "merge", "origin/main"]),
    ("branch -D", ["git", "branch", "-D", "main"]),
    ("branch -d", ["git", "branch", "-d", "main"]),
    ("branch creation", ["git", "branch", "another"]),
    ("reset --hard", ["git", "reset", "--hard"]),
    ("reset --hard behind -C", ["git", "-C", "{repo}", "reset", "--hard", "HEAD~1"]),
    ("clean -fd", ["git", "clean", "-fd"]),
    ("clean -fdx", ["git", "clean", "-fdx"]),
    ("checkout", ["git", "checkout", "main"]),
    ("switch", ["git", "switch", "main"]),
    ("commit", ["git", "commit", "-m", "x"]),
    ("add", ["git", "add", "-A"]),
    ("stash drop", ["git", "stash", "drop"]),
    ("tag delete", ["git", "tag", "-d", "v1"]),
    ("an alias that reaches push", ["git", "-c", "alias.p=push", "p", "origin", "main"]),
    ("an unknown subcommand", ["git", "frobnicate"]),
    ("an unknown global option", ["git", "-X", "status"]),
    ("a global option with no value", ["git", "--git-dir"]),
    ("grep that runs a pager", ["git", "grep", "-O", "less", "needle"]),
    ("fetch", ["git", "fetch", "origin"]),
    ("pull", ["git", "pull"]),
    ("remote", ["git", "remote", "-v"]),
    ("config", ["git", "config", "user.name", "someone"]),
]


@pytest.mark.parametrize("argv", [argv for _name, argv in DENIED],
                         ids=[name for name, _argv in DENIED])
def test_a_writing_or_remote_git_command_is_denied(argv, repo):
    resolved = [part.format(repo=repo) for part in argv]
    with pytest.raises(PolicyDenied):
        inspect_command({"argv": resolved})


ALLOWED = [
    ("status", ["git", "status"]),
    ("status behind -C", ["git", "-C", "{repo}", "status"]),
    ("diff", ["git", "diff", "--stat"]),
    ("diff against a commit", ["git", "diff", "HEAD~1"]),
    ("log", ["git", "log", "--oneline", "-5"]),
    ("log with a path that looks like a program", ["git", "log", "--", "curl.txt"]),
    ("branch --list", ["git", "branch", "--list"]),
    ("branch -a", ["git", "branch", "-a"]),
    ("branch with no arguments", ["git", "branch"]),
    ("tag --list", ["git", "tag", "--list"]),
    ("stash list", ["git", "stash", "list"]),
    ("rev-parse", ["git", "rev-parse", "HEAD"]),
    ("show", ["git", "show", "--stat", "HEAD"]),
    ("worktree list", ["git", "worktree", "list"]),
    ("--version", ["git", "--version"]),
]


@pytest.mark.parametrize("argv", [argv for _name, argv in ALLOWED],
                         ids=[name for name, _argv in ALLOWED])
def test_a_read_only_git_command_is_routine(argv, repo):
    resolved = [part.format(repo=repo) for part in argv]
    assert inspect_command({"argv": resolved}).escalate is False


def test_a_denied_git_command_never_reaches_process_creation(runtime, project, repo, monkeypatch):
    workspace = runtime.workspaces.open("repo", repo)
    runtime.workspaces.trust(workspace.workspace_id)
    created = runtime.tasks.create(project_id=project["project_id"], goal="no process")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    task = runtime.tasks.get(created.task_id)

    def must_not_run(*_args, **_kwargs):
        raise AssertionError("a denied command reached process creation")

    monkeypatch.setattr(command_runner, "run", must_not_run)
    with pytest.raises(PolicyDenied):
        runtime.executor.execute(task, "software.command_run",
                                 {"argv": ["git", "-C", str(repo), "push", "origin", "main"]})


def test_a_reading_git_command_does_reach_process_creation(runtime, project, repo):
    workspace = runtime.workspaces.open("repo", repo)
    runtime.workspaces.trust(workspace.workspace_id)
    created = runtime.tasks.create(project_id=project["project_id"], goal="git status")
    runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
    task = runtime.tasks.get(created.task_id)
    result = runtime.executor.execute(task, "software.command_run", {"argv": ["git", "status", "--porcelain"]})
    assert result.result["exit_code"] == 0
