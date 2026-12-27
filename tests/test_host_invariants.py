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

#: Invariant -> the tests that measure it. The names are the canonical inventory
#: from the Revision 9 plan (section 5.1 invariant table), spelled exactly.
INVARIANT_TESTS: dict[str, tuple[str, ...]] = {
    "I1 one request in flight": ("test_no_second_action_while_busy",),
    "I2 confirmed dead before continuing": (
        "test_child_that_ignores_terminate_is_killed",
        "test_kill_confirmed_before_next_dispatch",
    ),
    "I3 unknown outcome never re-executed": ("test_unknown_effect_is_not_retried",),
    "I4 every abandonment recorded": ("test_killed_action_leaves_recovery_record",),
    "I5 recovery needs evidence": ("test_session_requires_resolution_before_idle",),
    "I6 one lease holder": (
        "test_two_tasks_cannot_hold_lease",
        "test_orphaned_lease_released",
    ),
    "I7 no dispatch in unsafe states": ("test_no_dispatch_in_unsafe_states",),
    "I8 deadline ends dead or quarantined": ("test_timeout_always_ends_dead_or_quarantined",),
    "I9 batch stops on desktop change": ("test_batch_stops_on_desktop_change",),
    "I10 no physical action without a live grant": (
        "test_no_action_without_grant",
        "test_inactivity_never_creates_a_grant",
        "test_only_the_owner_command_writes_availability",
    ),
    "I11 activity is subtractive only": ("test_each_signal_revokes", "test_activity_never_grants"),
    "I12 grant expires; revocation survives a restart": (
        "test_grant_expires",
        "test_revocation_survives_restart",
    ),
    "I13 background exemption is exactly two tools": (
        "test_exempt_set_is_exactly_the_two_read_tools",
        "test_every_host_tool_is_classified",
    ),
}

#: The evidence each invariant owes. E1 is what these tests are; E2 is Windows CI
#: or a controlled Windows integration run, and nothing in this repository has
#: produced it yet.
INVARIANT_EVIDENCE: dict[str, tuple[str, ...]] = {
    "I1": ("E1", "E2"),
    "I2": ("E1", "E2"),
    "I8": ("E1", "E2"),
    "I9": ("E1", "E2"),
}


# -- the assembly ---------------------------------------------------------

def _defined_tests() -> set[str]:
    names: set[str] = set()
    for path in TESTS_DIR.glob("test_*.py"):
        names |= set(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(encoding="utf-8"), re.M))
    return names


def test_all_thirteen_invariants_are_mapped():
    assert len(INVARIANT_TESTS) == 13


def test_each_invariant_has_at_least_one_test():
    empty = [name for name, tests in INVARIANT_TESTS.items() if not tests]
    assert empty == []


def test_exactly_four_invariants_owe_windows_evidence():
    assert set(INVARIANT_EVIDENCE) == {"I1", "I2", "I8", "I9"}
    for name, levels in INVARIANT_EVIDENCE.items():
        assert levels == ("E1", "E2"), name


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

def test_session_requires_resolution_before_idle(guard):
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
    # Six since the capability-completion work added host.windows_process. The
    # exempt set above is still exactly the two reads: the count grew, the
    # exemption did not.
    assert len(HOST_TOOLS) == 6
    for name in HOST_TOOLS:
        assert classify(name) in ("exempt", "gated")
    assert classify("host.windows_act") == GATED
    assert classify("host.windows_launch") == GATED
    assert classify("host.windows_process") == GATED
    assert is_exempt("host.windows_read_tree") is True
    # An unknown name is gated, never exempt by default.
    assert classify("host.something_new") == GATED
