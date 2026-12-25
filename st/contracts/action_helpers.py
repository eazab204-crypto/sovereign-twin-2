"""Small shared validators for action-shaped contracts."""

from __future__ import annotations

from .enums import ActionStatus
from .failure import FailureInfo

_FAILURE_STATUSES = {ActionStatus.ERROR, ActionStatus.TIMEOUT, ActionStatus.DENIED}


def require_consistent_status(status: ActionStatus, error: FailureInfo | None) -> None:
    """A status and its error body must agree.

    A receipt that says ``ok`` while carrying an error, or ``error`` with no
    error, is the kind of plausible-but-wrong record an audit cannot recover
    from.
    """

    if status in _FAILURE_STATUSES and error is None:
        raise ValueError(f"status {status.value!r} requires an error body")
    if status not in _FAILURE_STATUSES and error is not None:
        raise ValueError(f"status {status.value!r} must not carry an error body")
