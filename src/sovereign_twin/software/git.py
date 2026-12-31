"""Read-only git facts, taken from the git CLI in argv form.

Nothing here writes to a repository: no add, no commit, no checkout, no reset.
Every call passes ``-C <root>`` and ``--no-pager``, uses an argument vector, and
puts ``--`` before any path so a path can never be read as an option. The
output is what git printed, not a reinterpretation of it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from ..errors import SovereignError

GIT_TIMEOUT_S = 20


class GitError(SovereignError):
    """git refused, or this directory is not a repository."""


def _git(root: Path, *args: str, timeout: float = GIT_TIMEOUT_S, stdin: str | None = None) -> str:
    """Run git and return what it printed.

    Text handed to git is a byte-exact protocol, so it is passed as UTF-8 bytes
    with no newline translation. Python's text mode rewrites every ``\n`` as
    ``\r\n`` on Windows, and a patch delivered that way no longer matches the
    file it patches: git reported "patch does not apply" on an untouched file.
    Output is decoded here for the same reason, with replacement, so one odd
    byte in a path cannot turn a read into a crash.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "--no-pager", *args],
            capture_output=True, timeout=timeout,
            input=stdin.encode("utf-8") if stdin is not None else None,
        )
    except FileNotFoundError as exc:
        raise GitError("git is not installed or not on PATH") from exc
    except subprocess.SubprocessError as exc:
        raise GitError(f"git {args[0]} did not finish: {exc}") from exc
    stdout = done.stdout.decode("utf-8", errors="replace")
    if done.returncode != 0:
        stderr = done.stderr.decode("utf-8", errors="replace")
        message = (stderr or stdout).strip().splitlines()
        first = message[0] if message else "no message"
        if "Author identity unknown" in stderr or "tell me who you are" in stderr:
            first = (f"{first}; this repository has no git identity, so set user.name "
                     "and user.email in it (git config user.name / user.email) and commit again")
        raise GitError(f"git {args[0]} failed: {first}")
    return stdout


def _git_nul(root: Path, *args: str, timeout: float = GIT_TIMEOUT_S) -> list[str]:
    """Run git and split its output on NUL, never on whitespace.

    ``git diff --name-only`` prints one path per line, and a path may contain a
    space, a tab or a newline. Splitting that text on whitespace turns
    ``my notes.md`` into two paths, which then disagree with the change set the
    task recorded and with the owner-dirty set - the check passes for the wrong
    reason. ``-z`` is git's own answer: paths separated by NUL and never quoted,
    so the bytes are the path.
    """
    text = _git(root, *args, "-z", timeout=timeout)
    return [part for part in text.split("\x00") if part]


def staged_paths(root: Path) -> list[str]:
    """Exactly what is staged, with every byte of each path intact."""
    require_repository(root)
    return _git_nul(root, "diff", "--cached", "--name-only")


def require_repository(root: Path) -> None:
    try:
        inside = _git(root, "rev-parse", "--is-inside-work-tree").strip()
    except GitError as exc:
        raise GitError(f"{root} is not a git repository: {exc}") from exc
    if inside != "true":
        raise GitError(f"{root} is not a git repository")


def status(root: Path) -> dict:
    require_repository(root)
    # -z is what makes the paths exact: without it git quotes a path that holds a
    # non-ASCII byte or a backslash, and the quoted spelling matches nothing the
    # task recorded.
    fields = _git(root, "status", "--porcelain=v1", "--branch", "-z").split("\x00")
    branch_line = ""
    entries: list[tuple[str, str]] = []
    index = 0
    if fields and fields[0].startswith("##"):
        branch_line = fields[0]
        index = 1
    while index < len(fields):
        entry = fields[index]
        index += 1
        if not entry:
            continue
        code, path = entry[:2], entry[3:]
        if "R" in code or "C" in code:
            index += 1  # the rename's source path follows as its own field
        entries.append((code, path))
    staged, unstaged, untracked = [], [], []
    for code, path in entries:
        if code == "??":
            untracked.append(path)
            continue
        if code[0] not in (" ", "?"):
            staged.append({"path": path, "code": code[0]})
        if code[1] != " ":
            unstaged.append({"path": path, "code": code[1]})
    head = None
    try:
        head = _git(root, "rev-parse", "HEAD").strip()
    except GitError:
        head = None  # a repository with no commits yet
    ahead = behind = None
    if "[" in branch_line and "]" in branch_line:
        inside = branch_line[branch_line.index("[") + 1:branch_line.index("]")]
        for part in inside.split(","):
            part = part.strip()
            if part.startswith("ahead "):
                ahead = int(part.split()[1])
            elif part.startswith("behind "):
                behind = int(part.split()[1])
    return {
        "branch_line": branch_line,
        "branch": branch_line[3:].split("...")[0] if branch_line.startswith("## ") else None,
        "head": head,
        "clean": not entries,
        "staged": staged,
        "unstaged": unstaged,
        "untracked": untracked,
        "ahead": ahead,
        "behind": behind,
    }


def diff(root: Path, *, staged: bool = False, commit: str | None = None,
         paths: list[str] | None = None) -> dict:
    require_repository(root)
    arguments = ["diff", "--no-color"]
    if staged:
        arguments.append("--cached")
    if commit:
        # One commit's own change, not "that commit against the working tree".
        arguments.append(f"{commit}^!")
    arguments.append("--")
    if paths:
        arguments.extend(paths)
    text = _git(root, *arguments)
    # The header lines are not a path parser: "diff --git a/x b/y" is ambiguous
    # the moment a path holds a space. The names come from git itself instead,
    # NUL separated, with -z placed before the "--" so it is never read as a path.
    name_arguments = ["diff", "--name-only", "-z"]
    if staged:
        name_arguments.append("--cached")
    if commit:
        name_arguments.append(f"{commit}^!")
    name_arguments.append("--")
    if paths:
        name_arguments.extend(paths)
    changed = sorted({part for part in _git(root, *name_arguments).split("\x00") if part})
    return {"staged": staged, "commit": commit, "paths": paths or [], "diff": text,
            "changed_files": changed}


def log(root: Path, *, limit: int = 20) -> dict:
    require_repository(root)
    raw = _git(root, "log", f"-{int(limit)}", "--name-only", "--pretty=format:%H%x1f%an%x1f%ad%x1f%s",
                "--date=iso-strict")
    commits = []
    current = None
    for line in raw.splitlines():
        if "\x1f" in line:
            sha, author, date, subject = line.split("\x1f", 3)
            current = {"sha": sha, "author": author, "date": date, "subject": subject, "files": []}
            commits.append(current)
        elif line.strip() and current is not None:
            current["files"].append(line.strip())
    return {"commits": commits, "count": len(commits)}


def branches(root: Path) -> dict:
    require_repository(root)
    current = _git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    names = [line.strip(" *") for line in _git(root, "branch", "--list", "--format=%(refname:short)").splitlines()]
    head = None
    try:
        head = _git(root, "rev-parse", "HEAD").strip()
    except GitError:
        head = None
    return {"current": current, "branches": [n for n in names if n], "head": head}


# -- writing ---------------------------------------------------------------

def create_branch(root: Path, name: str) -> dict:
    require_repository(root)
    if not name.strip() or name.startswith("-"):
        raise GitError(f"{name!r} is not a usable branch name")
    _git(root, "branch", name)
    return {"created": name, "branches": branches(root)["branches"]}


def switch_branch(root: Path, name: str) -> dict:
    require_repository(root)
    current = status(root)
    if not current["clean"]:
        # A switch with changes in the way either carries them to another branch
        # or refuses halfway; neither is something a tool decides for the owner.
        raise GitError(
            "the working tree has uncommitted changes; commit or discard them before switching branches"
        )
    _git(root, "checkout", name)
    return {"branch": name, "head": _git(root, "rev-parse", "HEAD").strip()}


def stage(root: Path, paths: list[str]) -> dict:
    require_repository(root)
    if not paths:
        raise GitError("staging needs at least one path")
    _git(root, "add", "--", *paths)
    return {"staged": staged_paths(root)}


def commit(root: Path, message: str) -> dict:
    require_repository(root)
    if not message.strip():
        raise GitError("a commit needs a message")
    staged = staged_paths(root)
    if not staged:
        raise GitError("nothing is staged; there is nothing to commit")
    _git(root, "commit", "-m", message)
    return {"sha": _git(root, "rev-parse", "HEAD").strip(), "files": staged,
            "subject": _git(root, "log", "-1", "--pretty=%s").strip()}


def patch_paths(patch: str) -> list[str]:
    """Every path a unified diff names, from its +++ headers."""
    paths: list[str] = []
    for line in patch.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip().split("\t")[0]
            if target in ("/dev/null", ""):
                continue
            if target.startswith("b/"):
                target = target[2:]
            paths.append(target)
    return sorted(set(paths))


def apply_to_index(root: Path, patch: str) -> dict:
    """Apply a unified diff to the working tree and the index, strictly."""
    require_repository(root)
    if not patch.strip():
        raise GitError("an empty patch changes nothing")
    paths = patch_paths(patch)
    if not paths:
        raise GitError("the patch names no file")
    # --check first: a conflicting patch must be refused before anything is
    # written, not half applied.
    _git(root, "apply", "--index", "--check", "--whitespace=nowarn", "-", stdin=patch)
    _git(root, "apply", "--index", "--whitespace=nowarn", "-", stdin=patch)
    staged = staged_paths(root)
    return {"paths": paths, "staged": staged}
