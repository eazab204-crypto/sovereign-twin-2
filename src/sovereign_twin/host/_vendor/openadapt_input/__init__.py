"""Vendored, presence-only subset of OpenAdapt's Windows input observer.

The only exported name is ``PresenceObserver``. See ``NOTICE.md`` for the exact
upstream commit, the files this was derived from, and what was removed.
"""

from __future__ import annotations

from .windows import (
    EVENT_CLASSES,
    InputObserverError,
    InputObserverPermissionError,
    InputObserverUnavailableError,
    PresenceObserver,
)

__all__ = [
    "EVENT_CLASSES",
    "InputObserverError",
    "InputObserverPermissionError",
    "InputObserverUnavailableError",
    "PresenceObserver",
]
