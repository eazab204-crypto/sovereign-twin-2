"""Host Agent error taxonomy (T3).

Every failure the host can raise deliberately is one of these, so a caller never
has to guess whether an exception means "unavailable", "stale", "denied",
"timed out" or "the desktop is in a state we refuse to act in". They all
subclass the Phase 0 ``SovereignError``, so existing handling keeps working.

Nothing here imports a Windows module.
"""

from __future__ import annotations

from typing import Any

from ..errors import PolicyDenied, SovereignError


class HostError(SovereignError):
    """Base class for every deliberate host failure."""

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail


class HostUnavailable(HostError):
    """The host cannot run here: not Windows, no provider, or the host is off."""


class DesktopUnavailable(PolicyDenied):
    """No owner grant is live, so a physical desktop action is refused."""


class DesktopExpired(DesktopUnavailable):
    """The grant ran out on its own (I12)."""


class DesktopRevoked(DesktopUnavailable):
    """A signal revoked the grant: lock, disconnect, physical input or a foreign
    foreground window (I11)."""


class StaleRef(HostError):
    """The element a reference named is no longer the element that was read.

    Raised when the identity no longer matches, when the element is gone, or
    when the reference is ambiguous. The action must not be sent.
    """


class AccessDeniedByIntegrity(HostError):
    """The operating system refused the operation, for example at a higher integrity level."""


class HostTimeout(HostError):
    """A bounded operation ran out of time."""


class ApplicationUnresponsive(HostTimeout):
    """The target window did not answer inside the probe deadline."""


class DesktopSuspect(HostError):
    """The session state is not safe for a new desktop action.

    Raised while the session is ``suspect``, ``recovering`` or ``quarantined``,
    and while containment or termination is unverified.
    """
