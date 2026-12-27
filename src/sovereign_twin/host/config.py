"""Host Agent configuration (Phase 1, T1).

Separate from the Phase 0 ``Settings`` on purpose. A17 keeps every existing file
under ``src/sovereign_twin/`` byte-identical, so the host settings live here and
are read only by the host entry point. Every value defaults to off, empty or the
approved safe default: importing this module changes nothing until the owner
enables the host explicitly.

The settings here are the ones the five tools consume (integration
architecture, section 8): the backend seam, the launch allowlist, the action
deadline, the tree caps, the lease requirement, plus the session settings T5
added. They are read only by the host entry point.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

from ..errors import ConfigurationError

#: The approved values for ``ST_HOST_PRESENCE_SOURCE``. ``handwritten`` is D8's
#: withdrawal path: it restores the hand-written detector and records that the
#: vendored adaptation was withdrawn.
PRESENCE_SOURCES: tuple[str, ...] = ("observer", "handwritten")
DEFAULT_PRESENCE_SOURCE = "observer"

#: The bounded window, after ``TerminateJobObject``, in which the job must read
#: empty and the worker's wait handle must be signalled. Past it: quarantine.
DEFAULT_JOB_VERIFY_TIMEOUT_S = 5.0
#: The poll interval inside that window.
DEFAULT_JOB_VERIFY_POLL_S = 0.05

#: The provider seam. ``pywinauto`` is the only implementation Phase 1 has.
BACKENDS: tuple[str, ...] = ("pywinauto",)
DEFAULT_BACKEND = "pywinauto"
#: The deadline before the child is terminated (architecture section 8).
DEFAULT_ACTION_TIMEOUT_S = 15.0
#: Caps on one tree read.
DEFAULT_TREE_MAX_NODES = 800
DEFAULT_TREE_MAX_DEPTH = 12

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def _env(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _flag(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _env(env, name)
    if raw is None:
        return default
    lowered = raw.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise ConfigurationError(f"{name} must be a boolean, got {raw!r}")


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = _env(env, name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a whole number, got {raw!r}") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be greater than zero, got {raw!r}")
    return value


def _csv(env: Mapping[str, str], name: str) -> tuple[str, ...]:
    raw = _env(env, name)
    if raw is None:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _positive_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = _env(env, name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be greater than zero, got {raw!r}")
    return value


@dataclass(frozen=True)
class HostSettings:
    """Resolved Host Agent configuration for one process."""

    enabled: bool = False
    presence_source: str = DEFAULT_PRESENCE_SOURCE
    job_verify_timeout_s: float = DEFAULT_JOB_VERIFY_TIMEOUT_S
    job_verify_poll_s: float = DEFAULT_JOB_VERIFY_POLL_S
    backend: str = DEFAULT_BACKEND
    launch_allowlist: tuple[str, ...] = ()
    action_timeout_s: float = DEFAULT_ACTION_TIMEOUT_S
    tree_max_nodes: int = DEFAULT_TREE_MAX_NODES
    tree_max_depth: int = DEFAULT_TREE_MAX_DEPTH
    require_lease: bool = True

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "HostSettings":
        """Read the host settings from an environment mapping.

        Unknown presence sources are rejected rather than silently defaulted: a
        typo must not decide which activity detector runs.
        """
        source = env if env is not None else os.environ

        presence_source = (
            _env(source, "ST_HOST_PRESENCE_SOURCE") or DEFAULT_PRESENCE_SOURCE
        ).lower()
        if presence_source not in PRESENCE_SOURCES:
            allowed = ", ".join(PRESENCE_SOURCES)
            raise ConfigurationError(
                "ST_HOST_PRESENCE_SOURCE must be one of "
                f"{allowed}; got {presence_source!r}"
            )

        timeout_s = _positive_float(
            source, "ST_HOST_JOB_VERIFY_TIMEOUT_S", DEFAULT_JOB_VERIFY_TIMEOUT_S
        )
        poll_s = _positive_float(
            source, "ST_HOST_JOB_VERIFY_POLL_S", DEFAULT_JOB_VERIFY_POLL_S
        )
        if poll_s >= timeout_s:
            raise ConfigurationError(
                "ST_HOST_JOB_VERIFY_POLL_S must be smaller than "
                f"ST_HOST_JOB_VERIFY_TIMEOUT_S ({poll_s} >= {timeout_s})"
            )

        backend = (_env(source, "ST_HOST_BACKEND") or DEFAULT_BACKEND).lower()
        if backend not in BACKENDS:
            raise ConfigurationError(
                f"ST_HOST_BACKEND must be one of {', '.join(BACKENDS)}; got {backend!r}"
            )

        return cls(
            enabled=_flag(source, "ST_HOST_ENABLED", False),
            presence_source=presence_source,
            job_verify_timeout_s=timeout_s,
            job_verify_poll_s=poll_s,
            backend=backend,
            launch_allowlist=_csv(source, "ST_HOST_LAUNCH_ALLOWLIST"),
            action_timeout_s=_positive_float(
                source, "ST_HOST_ACTION_TIMEOUT_S", DEFAULT_ACTION_TIMEOUT_S
            ),
            tree_max_nodes=_positive_int(
                source, "ST_HOST_TREE_MAX_NODES", DEFAULT_TREE_MAX_NODES
            ),
            tree_max_depth=_positive_int(
                source, "ST_HOST_TREE_MAX_DEPTH", DEFAULT_TREE_MAX_DEPTH
            ),
            require_lease=_flag(source, "ST_HOST_REQUIRE_LEASE", True),
        )

    def redacted(self) -> dict[str, object]:
        """Configuration summary safe to log or print.

        No host setting is a secret today. Any secret added later must appear
        here as a boolean (``..._present``) and never as its value.
        """
        return {
            "enabled": self.enabled,
            "presence_source": self.presence_source,
            "job_verify_timeout_s": self.job_verify_timeout_s,
            "job_verify_poll_s": self.job_verify_poll_s,
            "backend": self.backend,
            "launch_allowlist": list(self.launch_allowlist),
            "action_timeout_s": self.action_timeout_s,
            "tree_max_nodes": self.tree_max_nodes,
            "tree_max_depth": self.tree_max_depth,
            "require_lease": self.require_lease,
        }
