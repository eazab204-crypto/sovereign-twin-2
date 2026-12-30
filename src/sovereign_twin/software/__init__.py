"""Software-engineering backend: the OpenHands adapter and the Phase 2 workspace.

The adapter came first (Phase 0). Phase 2 adds the workspace, which is the only
filesystem root a software tool may touch and the place the trust decision lives.
"""

from .openhands_backend import OpenHandsBackend, probe_environment
from .workspace import (
    CODE_EXECUTION,
    GIT,
    PLAIN,
    TRUSTED,
    UNTRUSTED,
    TRUST_VALUES,
    Workspace,
    WorkspaceError,
    WorkspaceEscape,
    WorkspaceService,
)

__all__ = [
    "OpenHandsBackend", "probe_environment",
    "CODE_EXECUTION", "GIT", "PLAIN", "TRUSTED", "UNTRUSTED", "TRUST_VALUES",
    "Workspace", "WorkspaceError", "WorkspaceEscape", "WorkspaceService",
]
