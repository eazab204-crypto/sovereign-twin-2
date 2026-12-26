"""T5-I: the thirteen invariants, each with the test that measures it.

This module is the assembly the design asks for: a mapping from every invariant
to the tests that measure it, a check that each named test actually exists, and
the handful of invariant tests that had no home yet (I3, I5, I9, I13).

If a future change deletes or renames one of these tests, this module fails. That
is the point: the invariant is not "covered" because someone remembers it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.host.availability import AvailabilityService
from sovereign_twin.host.errors import DesktopSuspect
from sovereign_twin.host.exempt import EXEMPT_TOOLS, GATED, HOST_TOOLS, classify, is_exempt
from sovereign_twin.host.windows_guard import QUARANTINED, RECOVERING, SessionStore, WindowsGuard
from sovereign_twin.host.session_schema import migrate_host
from sovereign_twin.store import Database

TESTS_DIR = Path("tests")

#: Invariant -> the tests that measure it. Every name must exist.
INVARIANT_TESTS: dict[str, tuple[str, ...]] = {
    "I1 one request in flight": (
        "test_dispatch_refuses_a_second_request_while_busy",
    ),
    "I2 confirmed termination before continuing": (
        "test_terminate_job_removes_worker_and_descendant",
        "test_no_dispatch_while_containment_unverified",
        "test_no_dispatch_while_termination_unverified",
    ),
    "I3 an unknown outcome is never re-executed": (
        "test_unknown_effect_is_not_retried",
        "test_unknown_outcome_is_never_re_executed",
    ),
    "I4 every abandonment is recorded": (
        "test_killed_action_leaves_recovery_record",
    ),
    "I5 recovery requires evidence": (
        "test_recovery_requires_evidence",
    ),
    "I6 one lease holder": (
        "test_dispatch_requires_a_lease",
        "test_dispatch_refuses_a_foreign_lease_holder",
        "test_only_one_lease_holder_at_a_time",
    ),
    "I7 no dispatch in an unsafe state": (
        "test_dispatch_refuses_a_second_request_while_busy",
        "test_no_dispatch_while_containment_unverified",
    ),
    "I8 a deadline ends dead or quarantined": (
        "test_timeout_always_ends_dead_or_quarantined",
        "test_failed_termination_leaves_session_quarantined",
    ),
    "I9 a batch stops on a desktop change": (
        "test_batch_stops_on_desktop_change",
        "test_a_batch_is_capped_at_eight_steps",
    ),
    "I10 no physical action without a live grant": (
        "test_dispatch_requires_a_live_grant",
        "test_a_dispatch_without_a_grant_is_refused",
    ),
    "I11 activity is subtractive only": (
        "test_every_signal_revokes",
        "test_activity_never_grants",
    ),
    "I12 grant expiry and durable revocation": (
        "test_expiry_is_evaluated_at_every_dispatch_not_cached",
        "test_revocation_survives_a_restart",
    ),
    "I13 exactly two background exemptions": (
        "test_exempt_set_is_exactly_the_two_read_tools",
        "test_every_host_tool_is_classified",
    ),
}


# -- the assembly ---------------------------------------------------------

def _defined_tests() -> set[str]:
    names: set[str] = set()
    for path in TESTS_DIR.glob("test_*.py"):
        names |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(encoding="utf-8"), re.M))
    return names


def test_all_thirteen_invariants_are_mapped():
    assert len(INVARIANT_TESTS) == 13


def test_every_named_invariant_test_exists():
    defined = _defined_tests()
    missing = {
        invariant: [name for name in names if name not in defined]
        for invariant, names in INVARIANT_TESTS.items()
    }
    missing = {key: value for key, value in missing.items() if value}
    assert missing == {}, f"invariant tests are missing: {missing}"


# -- fixtures for the new tests ------------------------------------------

class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class Ledger:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def append(self, type: str, *, payload=None, **kwargs) -> None:
        self.events.append((type, payload or {}))


class Worker:
    def __init__(self) -> None:
        self.pid = 4242
        self.sent: list[dict] = []

    def send(self, request: dict) -> None:
        self.sent.append(request)


class Jobs:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.active = 0
        self.dead = True

    def create(self) -> None:
        self.calls.append("create")

    def assign(self, pid: int) -> None:
        self.calls.append("assign")

    def verify_assignment(self, pid: int) -> bool:
        self.calls.append("verify_assignment")
        return True

    def terminate(self, exit_code: int) -> None:
        self.calls.append("terminate")

    def active_count(self) -> int:
        return self.active

    def wait_dead(self, timeout_s: float) -> bool:
        return self.dead

    def close(self) -> None:
        self.calls.append("close")


@pytest.fixture()
def guard(tmp_path):
    db = Database(tmp_path / "host.sqlite")
    migrate_host(db, now="2026-12-26T20:00:00+00:00")
    from datetime import datetime, timezone

    availability = AvailabilityService(
        db, ttl_s=600, clock=lambda: datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)
    )
    availability.grant()
    clock = Clock()
    worker = Worker()
    guard = WindowsGuard(store=SessionStore(db), availability=availability, jobs=Jobs(),
                         ledger=Ledger(), clock=clock, sleep=clock.sleep)
    guard.start(worker=worker)
    guard.acquire_lease("task-1")
    return guard, worker, availability


# -- I3: an unknown outcome is never re-executed -------------------------

def test_unknown_outcome_is_never_re_executed(guard):
    g, worker, _ = guard
    g.dispatch("op-1", {"action": "click"}, holder="task-1")
    assert len(worker.sent) == 1
    g.on_deadline("op-1")           # outcome is now unknown, session quarantined
    with pytest.raises(DesktopSuspect):
        g.dispatch("op-1", {"action": "click"}, holder="task-1")
    assert len(worker.sent) == 1, "an uncertain side effect must never be re-sent"


# -- I5: recovery requires evidence --------------------------------------

def test_recovery_requires_evidence(guard):
    g, worker, _ = guard
    g.dispatch("op-1", {"action": "click"}, holder="task-1")
    g.jobs.active = 0
    g.jobs.dead = True
    g.on_deadline("op-1")
    assert g.state == RECOVERING
    with pytest.raises(PolicyDenied):
        g.recover(worker=Worker())          # no evidence recorded
    with pytest.raises(PolicyDenied):
        g.resolve_recovery("   ")           # blank is not evidence
    g.resolve_recovery("the click landed; the receipt was written")
    g.recover(worker=Worker())


# -- I6: one lease holder ------------------------------------------------

def test_only_one_lease_holder_at_a_time(guard):
    g, _, _ = guard
    with pytest.raises(PolicyDenied):
        g.acquire_lease("task-2")
    assert g.lease_holder == "task-1"


# -- I9: a batch stops on a desktop change -------------------------------

def test_batch_stops_on_desktop_change(guard):
    g, worker, _ = guard
    desktop = {"title": "Notepad"}
    steps = [{"action": "click"}, {"action": "type_text", "text": "a"}, {"action": "key", "keys": "{ENTER}"}]

    def fingerprint():
        return desktop["title"]

    # The desktop changes after the first step.
    original_dispatch = g.dispatch

    def dispatch_then_move(operation_id, request, *, holder):
        original_dispatch(operation_id, request, holder=holder)
        desktop["title"] = "Something else"

    g.dispatch = dispatch_then_move  # type: ignore[assignment]
    with pytest.raises(DesktopSuspect) as excinfo:
        g.dispatch_batch("op-9", steps, holder="task-1", fingerprint=fingerprint)
    assert excinfo.value.detail["stopped_after"] == 1
    assert len(worker.sent) == 1, "the remaining steps must not be sent"


def test_a_batch_is_capped_at_eight_steps(guard):
    g, worker, _ = guard
    steps = [{"action": "click"} for _ in range(9)]
    with pytest.raises(PolicyDenied):
        g.dispatch_batch("op-9", steps, holder="task-1", fingerprint=lambda: "x")
    assert worker.sent == []


# -- I13: the closed exempt set ------------------------------------------

def test_exempt_set_is_exactly_the_two_read_tools():
    assert EXEMPT_TOOLS == {"host.windows_list_windows", "host.windows_read_tree"}
    assert len(EXEMPT_TOOLS) == 2


def test_every_host_tool_is_classified():
    assert len(HOST_TOOLS) == 5
    for name in HOST_TOOLS:
        assert classify(name) in ("exempt", "gated")
    assert classify("host.windows_act") == GATED
    assert classify("host.windows_launch") == GATED
    assert is_exempt("host.windows_read_tree") is True
    # An unknown name is gated, never exempt by default.
    assert classify("host.something_new") == GATED
