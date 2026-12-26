"""Host Agent configuration (Phase 1, T1).

Separate from the Phase 0 ``Settings`` on purpose. A17 keeps every existing file
under ``src/sovereign_twin/`` byte-identical, so the host settings live here and
are read only by the host entry point. Every value defaults to off, empty or the
approved safe default: importing this module changes nothing until the owner
enables the host explicitly.

The four settings are the ones the approved design lists (integration
architecture, section 3.1). The action deadline and the lease and grant TTLs are
values fixed in T5, not environment settings, and they are deliberately absent
here.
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

        return cls(
            enabled=_flag(source, "ST_HOST_ENABLED", False),
            presence_source=presence_source,
            job_verify_timeout_s=timeout_s,
            job_verify_poll_s=poll_s,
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
        }
