"""The workspace: the only filesystem root a Phase 2 tool may touch.

Two decisions live here and nowhere else, so a later tool cannot make them
differently:

**Containment.** ``resolve()`` is the single path validator. It refuses a path
that leaves the root after resolution, a symlink or reparse point (inside or
outside, because a link is not the file the caller named), a device name, an
alternate data stream, a trailing dot or space, a drive-relative path, a UNC or
extended-length prefix, and a path beyond the Windows limit. A tool that opens a
file without calling it is a bug in that tool, not a second policy.

**Trust.** A workspace is ``untrusted`` until the owner says otherwise, and code
execution in an untrusted workspace needs a grant naming the commit it applies
to. The grant lapses when the head moves, because the owner authorised one tree
of code, not a moving one. ``pytest``, ``npm test``, ``setup.py`` and a
``Makefile`` are arbitrary code; none of them is safe because of its name.

Nothing here is isolation. A workspace is a boundary for the runtime's own
tools, and every description says so.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..clock import iso
from ..errors import PolicyDenied, SovereignError
from ..ids import new_id, sha256_text
from ..ledger import EventLedger
from ..store import Database

TRUSTED = "trusted"
UNTRUSTED = "untrusted"
TRUST_VALUES = (TRUSTED, UNTRUSTED)

GIT = "git"
PLAIN = "plain"

CODE_EXECUTION = "code_execution"

#: Windows refuses paths at or beyond this length unless they carry the
#: extended-length prefix, which this module refuses outright.
MAX_PATH_CHARS = 259

#: FILE_ATTRIBUTE_REPARSE_POINT. A junction or a mount point carries it.
FILE_ATTRIBUTE_REPARSE_POINT = 0x400

#: Device names Windows reserves in every directory.
RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


class WorkspaceError(SovereignError):
    """A workspace cannot be opened, bound or trusted as asked."""


class WorkspaceEscape(WorkspaceError):
    """A path is outside the workspace, or shaped so it cannot be trusted."""


@dataclass(frozen=True)
class Workspace:
    workspace_id: str
    name: str
    root: str
    kind: str
    remote: str | None
    default_branch: str | None
    trust: str
    meta: dict
    created_at: str

    def to_dict(self) -> dict:
        return {
            "workspace_id": self.workspace_id,
            "name": self.name,
            "root": self.root,
            "kind": self.kind,
            "remote": self.remote,
            "default_branch": self.default_branch,
            "trust": self.trust,
            "meta": self.meta,
            "created_at": self.created_at,
            "sandbox": "none",
        }


def _key(path: str | Path) -> str:
    """The comparison form of a path: normalised, case-folded, no trailing separator."""
    return os.path.normcase(os.path.normpath(str(path)))


def _under(root: Path, candidate: Path) -> bool:
    root_key, candidate_key = _key(root), _key(candidate)
    return candidate_key == root_key or candidate_key.startswith(root_key + os.sep)


def _is_reparse(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if os.path.islink(path):
        return True
    return bool(getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def _reserved(component: str) -> bool:
    stem = component.split(".", 1)[0].strip().upper()
    return stem in RESERVED_NAMES


def _components(path: Path) -> list[str]:
    """The path's own components, without the drive or the leading separator."""
    parts = list(path.parts)
    return parts[1:] if path.anchor else parts


def _git_facts(root: Path) -> dict:
    """What git says about this directory, or that it is not a repository."""

    def run(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", "-C", str(root), *args],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    if run("rev-parse", "--is-inside-work-tree") != "true":
        return {"kind": PLAIN, "remote": None, "default_branch": None, "head": None}
    return {
        "kind": GIT,
        "remote": run("remote", "get-url", "origin"),
        "default_branch": run("rev-parse", "--abbrev-ref", "HEAD"),
        "head": run("rev-parse", "HEAD"),
    }


class WorkspaceService:
    def __init__(
        self,
        db: Database,
        ledger: EventLedger,
        *,
        allowed_roots: tuple[Path, ...] | list[Path] | None = None,
        facts: Callable[[Path], dict] | None = None,
    ):
        self.db = db
        self.ledger = ledger
        self.allowed_roots = tuple(Path(r).resolve() for r in (allowed_roots or ()))
        self._facts = facts or _git_facts

    # -- reading -----------------------------------------------------------
    def _row(self, row) -> Workspace:
        return Workspace(
            workspace_id=row["workspace_id"], name=row["name"], root=row["root"],
            kind=row["kind"], remote=row["remote"], default_branch=row["default_branch"],
            trust=row["trust"], meta=json.loads(row["meta"] or "{}"), created_at=row["created_at"],
        )

    def get(self, workspace_id: str) -> Workspace:
        row = self.db.query_one("SELECT * FROM workspaces WHERE workspace_id = ?", (workspace_id,))
        if row is None:
            raise WorkspaceError(f"unknown workspace: {workspace_id}")
        return self._row(row)

    def by_root(self, root: str | Path) -> Workspace | None:
        row = self.db.query_one("SELECT * FROM workspaces WHERE root = ?", (str(Path(root).resolve()),))
        return self._row(row) if row else None

    def all(self) -> list[Workspace]:
        return [self._row(r) for r in self.db.query("SELECT * FROM workspaces ORDER BY created_at")]

    def head(self, workspace_id: str) -> str | None:
        return self._facts(Path(self.get(workspace_id).root)).get("head")

    # -- opening -----------------------------------------------------------
    def open(self, name: str, root: str | Path, *, trust: str = UNTRUSTED,
             meta: dict | None = None) -> Workspace:
        if trust not in TRUST_VALUES:
            raise WorkspaceError(f"unknown trust class: {trust}")
        if not str(name).strip():
            raise WorkspaceError("a workspace needs a name")
        candidate = Path(root).expanduser()
        if not candidate.is_dir():
            raise WorkspaceError(f"workspace root is not a directory: {root}")
        resolved = Path(os.path.realpath(candidate))
        if self.allowed_roots and not any(_under(allowed, resolved) for allowed in self.allowed_roots):
            raise PolicyDenied(
                f"workspace root {resolved} is outside the configured workspace roots",
                tool="software.workspace_open",
            )
        existing = self.by_root(resolved)
        if existing is not None:
            raise WorkspaceError(
                f"a workspace is already open on {resolved} ({existing.workspace_id})"
            )
        facts = self._facts(resolved)
        workspace_id = new_id("wsp")
        now = iso()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO workspaces (workspace_id, name, root, kind, remote, default_branch, trust, meta,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (workspace_id, name, str(resolved), facts["kind"], facts.get("remote"),
                 facts.get("default_branch"), trust, json.dumps(meta or {}, sort_keys=True), now),
            )
            self.ledger.append(
                "workspace.opened",
                payload={"workspace_id": workspace_id, "root": str(resolved), "kind": facts["kind"],
                         "trust": trust, "remote": facts.get("remote")},
            )
            if trust == TRUSTED:
                self.ledger.append(
                    "workspace.trusted",
                    actor="owner",
                    payload={"workspace_id": workspace_id, "path_digest": sha256_text(str(resolved)),
                             "root": str(resolved)},
                )
        return self.get(workspace_id)

    # -- trust and the code-execution grant --------------------------------
    def trust(self, workspace_id: str, *, actor: str = "owner") -> Workspace:
        workspace = self.get(workspace_id)
        if workspace.trust == TRUSTED:
            return workspace
        with self.db.transaction():
            self.db.execute("UPDATE workspaces SET trust = ? WHERE workspace_id = ?", (TRUSTED, workspace_id))
            self.ledger.append(
                "workspace.trusted",
                actor=actor,
                payload={"workspace_id": workspace_id, "path_digest": sha256_text(workspace.root),
                         "root": workspace.root},
            )
        return self.get(workspace_id)

    def grant_code_execution(self, workspace_id: str, commit_sha: str, *, actor: str = "owner",
                             note: str = "") -> dict:
        workspace = self.get(workspace_id)
        if workspace.kind != GIT:
            raise WorkspaceError("code execution is granted per commit, and this workspace is not a repository")
        head = self.head(workspace_id)
        if not head:
            raise WorkspaceError("the repository has no commit to bind a grant to")
        if commit_sha != head:
            raise WorkspaceError(
                f"the grant must name the current head ({head[:12]}), not {str(commit_sha)[:12]}"
            )
        grant = {
            "grant_id": new_id("grt"),
            "workspace_id": workspace_id,
            "kind": CODE_EXECUTION,
            "commit_sha": head,
            "granted_by": actor,
            "granted_at": iso(),
            "note": note,
        }
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO workspace_grants (grant_id, workspace_id, kind, commit_sha, granted_by,"
                " granted_at, note, revoked_at) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                (grant["grant_id"], workspace_id, grant["kind"], grant["commit_sha"], actor,
                 grant["granted_at"], note),
            )
            self.ledger.append("workspace.code_execution_granted", actor=actor,
                               payload={"workspace_id": workspace_id, "commit_sha": head})
        return grant

    def grants(self, workspace_id: str) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM workspace_grants WHERE workspace_id = ? AND revoked_at IS NULL"
            " ORDER BY granted_at DESC", (workspace_id,),
        )
        return [dict(r) for r in rows]

    def code_execution_allowed(self, workspace_id: str) -> tuple[bool, str]:
        workspace = self.get(workspace_id)
        if workspace.trust == TRUSTED:
            return True, "the workspace is trusted"
        head = self.head(workspace_id)
        grants = [g for g in self.grants(workspace_id) if g["kind"] == CODE_EXECUTION]
        if head and any(g["commit_sha"] == head for g in grants):
            return True, f"granted for commit {head[:12]}"
        if grants:
            latest = grants[0]["commit_sha"]
            return False, (
                f"the code-execution grant lapsed: it was for {latest[:12]}, the head is "
                f"{(head or 'unknown')[:12]}"
            )
        return False, "code execution on an untrusted workspace"

    def require_code_execution(self, workspace_id: str, *, tool_name: str) -> None:
        allowed, reason = self.code_execution_allowed(workspace_id)
        if not allowed:
            raise PolicyDenied(reason, tool=tool_name)

    # -- the boundary ------------------------------------------------------
    def resolve(self, workspace_id: str, candidate: str | Path) -> Path:
        """Return the absolute path, or raise. The only path validator.

        The candidate is checked twice, on purpose. First as it was written:
        every component is inspected for a device name, a trailing dot or
        space, an alternate data stream, and every reparse point on the named
        path is refused, so a link is never followed even when it stays inside
        the root. Then lexically, with ``..`` collapsed and nothing read from
        the filesystem, so a parent traversal is refused by containment rather
        than by pattern. Only then is the path resolved, and the resolved path
        is checked for containment again before it is returned.
        """
        workspace = self.get(workspace_id)
        root = Path(workspace.root)
        raw = str(candidate)
        if not raw.strip():
            raise WorkspaceEscape("an empty path is not a file")
        if "\x00" in raw:
            raise WorkspaceEscape("the path contains a NUL byte")
        if raw.startswith("\\\\") or raw.startswith("//"):
            raise WorkspaceEscape(f"UNC and extended-length paths are refused: {raw}")
        drive, rest = os.path.splitdrive(raw)
        if drive and rest and not rest.startswith(("\\", "/")):
            raise WorkspaceEscape(f"a drive-relative path is refused: {raw}")
        joined = Path(raw)
        if not joined.is_absolute():
            joined = root / joined
        for component in _components(joined):
            if component in (".", ".."):
                continue  # refused by the lexical containment check below, when it leaves the root
            if _reserved(component):
                raise WorkspaceEscape(f"a reserved device name is refused: {component}")
            if component.endswith(".") or component.endswith(" "):
                raise WorkspaceEscape(f"a path component ending in a dot or space is refused: {component!r}")
            if os.name == "nt" and ":" in component:
                raise WorkspaceEscape(f"an alternate data stream is refused: {component}")
        lexical = Path(os.path.normpath(str(joined)))
        if not _under(root, lexical):
            raise WorkspaceEscape(f"{raw} resolves outside the workspace root {root}")
        if os.name == "nt" and len(str(lexical)) > MAX_PATH_CHARS:
            # Refused here, before resolution: an over-long path handed to the
            # filesystem comes back with an extended-length prefix, and that is
            # the shape this module refuses outright.
            raise WorkspaceEscape(f"the path is longer than {MAX_PATH_CHARS} characters: {lexical}")
        parts = lexical.relative_to(root).parts
        probe = root
        for index, component in enumerate(parts):
            probe = probe / component
            if _is_reparse(probe):
                raise WorkspaceEscape(
                    f"{probe} is a symlink or reparse point; Phase 2 tools do not follow them"
                )
            if index < len(parts) - 1 and probe.exists() and not probe.is_dir():
                raise WorkspaceEscape(
                    f"{probe} is a file, not a directory; nothing can live inside it"
                )
        resolved = Path(os.path.realpath(lexical))
        if not _under(root, resolved):
            raise WorkspaceEscape(f"{raw} resolves outside the workspace root {root}")
        if os.name == "nt" and len(str(resolved)) > MAX_PATH_CHARS:
            raise WorkspaceEscape(f"the path is longer than {MAX_PATH_CHARS} characters: {resolved}")
        return resolved

    def describe(self, workspace_id: str) -> dict:
        workspace = self.get(workspace_id)
        allowed, reason = self.code_execution_allowed(workspace_id)
        out = workspace.to_dict()
        out.update({
            "head": self.head(workspace_id),
            "code_execution_allowed": allowed,
            "code_execution_reason": reason,
            "grants": self.grants(workspace_id),
        })
        return out
