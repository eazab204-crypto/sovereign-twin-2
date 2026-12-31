"""Workspace configuration, kept out of the Phase 0 settings.

Phase 0's ``Settings`` is pinned field by field by a test, so that a later phase
cannot quietly change the meaning of an existing deployment. The workspace roots
are therefore their own object, the same way the host agent has its own
``HostSettings``. An empty list means no restriction: a single-user machine
names the root it wants, and the runtime records which one it opened.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from ..errors import ConfigurationError

#: The environment variable that limits which roots a workspace may open on.
ROOTS_ENV = "ST_WORKSPACE_ROOTS"
SHELL_ENV = "ST_SOFTWARE_SHELL"


def _roots(env: Mapping[str, str], base: Path) -> tuple[Path, ...]:
    raw = (env.get(ROOTS_ENV) or "").strip()
    if not raw:
        return ()
    roots: list[Path] = []
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        path = Path(piece).expanduser()
        if not path.is_absolute():
            path = base / path
        resolved = Path(os.path.realpath(path))
        if not resolved.is_dir():
            # A configured root that is not there is a typo, not a policy.
            raise ConfigurationError(f"{ROOTS_ENV} names a directory that does not exist: {piece}")
        roots.append(resolved)
    return tuple(roots)


@dataclass(frozen=True)
class WorkspaceSettings:
    """Resolved workspace configuration for one process."""

    roots: tuple[Path, ...] = ()
    #: A shell is the widest tool there is, so it is off unless the owner says
    #: otherwise in the environment, and even then it is approval-gated.
    shell_enabled: bool = False

    @classmethod
    def from_env(
        cls, env: Mapping[str, str] | None = None, *, base: Path | None = None
    ) -> "WorkspaceSettings":
        source = env if env is not None else os.environ
        shell = (source.get(SHELL_ENV) or "").strip().lower() in {"1", "true", "yes", "on"}
        return cls(roots=_roots(source, Path(base) if base is not None else Path.cwd()),
                   shell_enabled=shell)
