"""Time handling.

All persisted timestamps are timezone-aware UTC. Local timezone information is
carried alongside, never instead: the ledger stores the UTC instant plus the
IANA zone name and the offset that was in force, so an audit can answer both
"when did this happen" and "what time was it where the owner was".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ContractViolation


class Clock(Protocol):
    """Minimal clock interface so tests can be deterministic."""

    def now(self) -> datetime:  # pragma: no cover - protocol
        ...


class SystemClock:
    """Wall clock, always timezone-aware UTC."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


@dataclass
class FixedClock:
    """Deterministic clock for tests. Time only moves when told to."""

    current: datetime = field(default_factory=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))

    def __post_init__(self) -> None:
        self.current = ensure_utc(self.current)

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: float = 0.0, **kwargs: float) -> datetime:
        delta = timedelta(seconds=seconds, **kwargs)
        self.current = self.current + delta
        return self.current


def ensure_utc(value: datetime) -> datetime:
    """Return ``value`` as an aware UTC datetime.

    Naive datetimes are rejected rather than guessed at: an ambiguous instant in
    an audit log is worse than a loud failure.
    """

    if value.tzinfo is None or value.utcoffset() is None:
        raise ContractViolation(
            "naive datetime rejected: every kernel timestamp must be timezone-aware",
            value=value.isoformat(),
        )
    return value.astimezone(timezone.utc)


def resolve_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ContractViolation(
            f"unknown IANA timezone: {name!r}. On Windows the IANA database is not "
            "built in; install it with 'pip install tzdata'",
            timezone=name,
        ) from exc
    except ValueError as exc:
        raise ContractViolation(f"invalid IANA timezone: {name!r}") from exc


def offset_minutes(zone_name: str, at: datetime) -> int:
    """Offset in minutes that ``zone_name`` had at instant ``at``."""

    zone = resolve_zone(zone_name)
    offset = ensure_utc(at).astimezone(zone).utcoffset()
    if offset is None:  # pragma: no cover - ZoneInfo always yields an offset
        raise ContractViolation(f"timezone {zone_name!r} produced no UTC offset")
    return int(offset.total_seconds() // 60)
