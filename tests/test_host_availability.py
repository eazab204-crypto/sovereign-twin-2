"""T5: the availability grant is explicit, bounded, durable and subtractive.

The grant is the difference between "the agent may look at this desktop" and
"the agent may act on it", so these tests are about the ways it must fail closed:
never granted, expired, revoked, revoked after expiry, and a restart in between.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.host.availability import (
    DEFAULT_TTL_S,
    AvailabilityService,
    AvailabilityStatus,
)
from sovereign_twin.host.session_schema import migrate_host
from sovereign_twin.store import Database


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "host.sqlite")
    migrate_host(database, now="2026-12-26T20:00:00+00:00")
    return database


@pytest.fixture()
def clock():
    return Clock(datetime(2026, 12, 26, 20, 0, 0, tzinfo=timezone.utc))


def _service(db, clock, ttl_s: float = 60.0) -> AvailabilityService:
    return AvailabilityService(db, ttl_s=ttl_s, clock=clock)


# -- nothing granted ------------------------------------------------------

def test_with_no_grant_nothing_is_live(db, clock):
    status = _service(db, clock).status()
    assert status.live is False
    assert status.granted_at is None
    assert "no availability grant" in status.reason


def test_a_dispatch_without_a_grant_is_refused(db, clock):
    with pytest.raises(PolicyDenied) as excinfo:
        _service(db, clock).require_live()
    assert "no availability grant" in str(excinfo.value)


# -- granting -------------------------------------------------------------

def test_a_grant_is_live_and_carries_its_window(db, clock):
    service = _service(db, clock, ttl_s=60)
    status = service.grant()
    assert status.live is True
    assert status.expires_at - status.granted_at == timedelta(seconds=60)
    assert status.remaining_s == pytest.approx(60.0)


def test_the_default_lifetime_is_fifteen_minutes(db, clock):
    service = AvailabilityService(db, clock=clock)
    assert service.ttl_s == DEFAULT_TTL_S == 900.0


def test_a_grant_can_be_issued_with_its_own_lifetime(db, clock):
    status = _service(db, clock).grant(ttl_s=5)
    assert status.expires_at - status.granted_at == timedelta(seconds=5)


@pytest.mark.parametrize("ttl", [0, -1])
def test_a_grant_must_have_a_positive_lifetime(db, clock, ttl):
    with pytest.raises(ValueError):
        _service(db, clock).grant(ttl_s=ttl)


def test_a_service_cannot_be_built_with_a_nonpositive_ttl(db, clock):
    with pytest.raises(ValueError):
        AvailabilityService(db, ttl_s=0, clock=clock)


# -- expiry ---------------------------------------------------------------

def test_grant_expires(db, clock):
    service = _service(db, clock, ttl_s=60)
    service.grant()
    clock.advance(59)
    assert service.require_live().live is True
    clock.advance(2)
    status = service.status()
    assert status.live is False
    assert status.remaining_s == 0.0
    assert "expired" in status.reason


def test_expiry_is_evaluated_at_every_dispatch_not_cached(db, clock):
    service = _service(db, clock, ttl_s=10)
    service.grant()
    assert service.require_live().live is True
    clock.advance(11)
    with pytest.raises(PolicyDenied):
        service.require_live()


# -- revocation -----------------------------------------------------------

def test_a_revocation_takes_effect_immediately(db, clock):
    service = _service(db, clock, ttl_s=600)
    service.grant()
    service.revoke("the owner locked the screen")
    status = service.status()
    assert status.live is False
    assert status.revoked_at is not None
    assert "revoked" in status.reason
    with pytest.raises(PolicyDenied):
        service.require_live()


def test_a_revocation_needs_a_reason(db, clock):
    service = _service(db, clock)
    service.grant()
    with pytest.raises(ValueError):
        service.revoke("   ")


def test_revoking_twice_keeps_the_latest_reason(db, clock):
    service = _service(db, clock)
    service.grant()
    service.revoke("first")
    service.revoke("second")
    assert service.status().revoke_reason == "second"


def test_revoking_before_any_grant_still_leaves_it_dead(db, clock):
    service = _service(db, clock)
    service.revoke("pre-emptive")
    assert service.status().live is False
    with pytest.raises(PolicyDenied):
        service.require_live()


def test_revocation_survives_restart(db, clock):
    first = _service(db, clock)
    first.grant()
    first.revoke("owner closed the laptop")
    # A new service object stands in for a new process over the same database.
    second = AvailabilityService(db, ttl_s=600, clock=clock)
    status = second.status()
    assert status.live is False
    assert "owner closed the laptop" in status.reason


def test_an_expired_grant_is_not_revived_by_restarting(db, clock):
    first = _service(db, clock, ttl_s=5)
    first.grant()
    clock.advance(10)
    second = AvailabilityService(db, ttl_s=600, clock=clock)
    assert second.status().live is False


# -- renewal is explicit --------------------------------------------------

def test_a_new_grant_is_a_new_decision_and_clears_the_revocation(db, clock):
    service = _service(db, clock, ttl_s=60)
    service.grant()
    service.revoke("paused")
    assert service.status().live is False
    renewed = service.grant()
    assert renewed.live is True
    assert renewed.revoked_at is None
    assert renewed.revoke_reason is None


def test_inactivity_never_creates_a_grant(db, clock):
    service = _service(db, clock, ttl_s=30)
    service.grant()
    original = service.status().expires_at
    clock.advance(20)
    # Asking for status, requiring liveness, and reading it again must all leave
    # the expiry exactly where it was.
    service.status()
    service.require_live()
    service.status()
    assert service.status().expires_at == original


def test_the_status_is_a_value_not_a_live_view(db, clock):
    service = _service(db, clock, ttl_s=60)
    status = service.grant()
    assert isinstance(status, AvailabilityStatus)
    clock.advance(120)
    # The old value still says what was true when it was read.
    assert status.live is True
    assert service.status().live is False


# -- I10: the only writer is the owner's command --------------------------

def test_only_the_owner_command_writes_availability():
    """Every writer of the availability table is enumerated: the set is one file."""
    root = Path(__file__).resolve().parents[1] / "src" / "sovereign_twin"
    writers = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if "host_desktop_availability" in path.read_text(encoding="utf-8")
    }
    assert writers == {"host/availability.py"}, writers
