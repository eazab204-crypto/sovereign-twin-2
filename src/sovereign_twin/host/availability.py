"""The owner availability grant (T5, D6, I10 to I13).

A desktop action is allowed only while a grant is live. The grant is:

* **explicit** - it is written by the owner's own command and by nothing else;
  there is no code path that grants it as a side effect of another operation;
* **bounded** - it carries a TTL and expires on its own;
* **durable** - granting and revoking are rows, so a restart cannot resurrect a
  revoked grant or forget an expired one;
* **evaluated at every dispatch** - `require_live()` is called before each
  action and re-reads the row, so nothing is cached and nothing is extended by
  activity;
* **subtractive** - activity signals can only revoke it (see `activity.py`).

There is deliberately no `extend()` and no automatic renewal: a new grant is a
new owner decision with a new TTL.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from ..errors import PolicyDenied
from ..store import Database

#: The default lifetime of one grant. Fifteen minutes is long enough to finish a
#: task step and short enough that a forgotten grant is not an open door.
DEFAULT_TTL_S = 900.0


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _refusal(status: "AvailabilityStatus") -> PolicyDenied:
    """The specific refusal the design names, not one generic denial."""
    from .errors import DesktopExpired, DesktopRevoked, DesktopUnavailable

    reason = status.reason or "desktop availability is not granted"
    if status.revoked_at is not None:
        return DesktopRevoked(reason, detail={"revoked_at": str(status.revoked_at)})
    if status.granted_at is not None and status.expires_at is not None:
        return DesktopExpired(reason, detail={"expires_at": str(status.expires_at)})
    return DesktopUnavailable(reason)


@dataclass(frozen=True)
class AvailabilityStatus:
    """What the owner has granted, and whether it is still live."""

    live: bool
    granted_at: datetime | None = None
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    revoke_reason: str | None = None
    remaining_s: float = 0.0

    @property
    def reason(self) -> str | None:
        """Why it is not live, in words the ledger can record."""
        if self.live:
            return None
        if self.granted_at is None:
            return "no availability grant has been issued"
        if self.revoked_at is not None:
            return f"the grant was revoked: {self.revoke_reason or 'no reason recorded'}"
        return "the grant has expired"


class AvailabilityService:
    """The only writer of the availability row."""

    def __init__(self, db: Database, *, ttl_s: float = DEFAULT_TTL_S,
                 clock: Callable[[], datetime] = _utc_now) -> None:
        if ttl_s <= 0:
            raise ValueError("a grant must have a positive lifetime")
        self.db = db
        self.ttl_s = float(ttl_s)
        self._clock = clock

    # -- reads ------------------------------------------------------------

    def status(self) -> AvailabilityStatus:
        rows = list(self.db.query("SELECT * FROM host_desktop_availability WHERE id = 1"))
        if not rows:
            return AvailabilityStatus(live=False)
        row = rows[0]
        granted_at = _parse(row["granted_at"])
        expires_at = _parse(row["expires_at"])
        revoked_at = _parse(row["revoked_at"])
        now = self._clock()
        remaining = 0.0
        if expires_at is not None:
            remaining = max(0.0, (expires_at - now).total_seconds())
        live = revoked_at is None and expires_at is not None and now < expires_at
        return AvailabilityStatus(
            live=live,
            granted_at=granted_at,
            expires_at=expires_at,
            revoked_at=revoked_at,
            revoke_reason=row["revoke_reason"],
            remaining_s=remaining if live else 0.0,
        )

    def require_live(self) -> AvailabilityStatus:
        """Called before every dispatch. Raises when the grant is not live."""
        status = self.status()
        if not status.live:
            raise _refusal(status)
        return status

    # -- writes -----------------------------------------------------------

    def grant(self, *, ttl_s: float | None = None) -> AvailabilityStatus:
        """Record an owner grant. The caller is the owner's command, not a task."""
        lifetime = self.ttl_s if ttl_s is None else float(ttl_s)
        if lifetime <= 0:
            raise ValueError("a grant must have a positive lifetime")
        now = self._clock()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO host_desktop_availability (id, granted_at, expires_at, revoked_at, revoke_reason) "
                "VALUES (1, ?, ?, NULL, NULL) "
                "ON CONFLICT(id) DO UPDATE SET granted_at = excluded.granted_at, "
                "expires_at = excluded.expires_at, revoked_at = NULL, revoke_reason = NULL",
                (_iso(now), _iso(now + timedelta(seconds=lifetime))),
            )
        return self.status()

    def revoke(self, reason: str) -> AvailabilityStatus:
        """Durably revoke. Idempotent, and never re-grants."""
        if not reason or not reason.strip():
            raise ValueError("a revocation must record a reason")
        now = self._clock()
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO host_desktop_availability (id, granted_at, expires_at, revoked_at, revoke_reason) "
                "VALUES (1, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET revoked_at = excluded.revoked_at, "
                "revoke_reason = excluded.revoke_reason",
                (_iso(now), _iso(now), _iso(now), reason.strip()),
            )
        return self.status()
