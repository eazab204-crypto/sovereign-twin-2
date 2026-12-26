"""T5: the eighteen containment and termination tests, at E1.

The names here are the canonical inventory from the implementation plan, spelled
exactly as they appear there. The job object is a fake, so what these tests prove
is the guard's procedure and its quarantine policy: the ordering, the verification
loop, the refusals, and the durability. What they cannot prove - that the Windows
kernel behaves this way - is T9's job, and nothing here claims it.
"""

from __future__ import annotations

import os
import sqlite3
import sys

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.host.availability import AvailabilityService
from sovereign_twin.host.errors import DesktopSuspect, HostUnavailable
from sovereign_twin.host.windows_guard import (
    CONTAINMENT_JOB,
    CONTAINMENT_NONE,
    EXIT_CODE_TIMEOUT,
    IDLE,
    QUARANTINED,
    RECOVERING,
    SUSPECT,
    SessionStore,
    WindowsGuard,
)
from sovereign_twin.host.windows_jobs import (
    BREAKAWAY_OK,
    KILL_ON_JOB_CLOSE,
    SILENT_BREAKAWAY_OK,
    PywinautoJobController,
)
from sovereign_twin.host.session_schema import migrate_host
from sovereign_twin.store import Database


# -- fixtures -------------------------------------------------------------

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

    def append(self, type: str, *, task_id=None, actor="kernel", payload=None, **kwargs) -> None:
        self.events.append((type, payload or {}))

    def types(self) -> list[str]:
        return [event[0] for event in self.events]

    def of(self, prefix: str) -> list[dict]:
        return [payload for kind, payload in self.events if kind.startswith(prefix)]


class FakeWorker:
    def __init__(self, pid: int = 4242, exit_code: int | None = None) -> None:
        self.pid = pid
        self.exit_code = exit_code
        self.sent: list[dict] = []

    def send(self, request: dict) -> None:
        self.sent.append(request)


class FakeJobs:
    """A job object that can be told how to behave, including how to fail."""

    def __init__(self, *, create_error: Exception | None = None,
                 assign_error: Exception | None = None,
                 verify: bool = True,
                 terminate_error: Exception | None = None,
                 active_series=(0,),
                 dead_series=(True,),
                 count_error: Exception | None = None) -> None:
        self.create_error = create_error
        self.assign_error = assign_error
        self.verify = verify
        self.terminate_error = terminate_error
        self.active_series = list(active_series)
        self.dead_series = list(dead_series)
        self.count_error = count_error
        self.calls: list[str] = []
        self.terminated_with: int | None = None
        self.closed = False
        self._active_index = 0
        self._dead_index = 0

    def create(self) -> None:
        self.calls.append("create")
        if self.create_error:
            raise self.create_error

    def assign(self, pid: int) -> None:
        self.calls.append("assign")
        if self.assign_error:
            raise self.assign_error

    def verify_assignment(self, pid: int) -> bool:
        self.calls.append("verify_assignment")
        return self.verify

    def terminate(self, exit_code: int) -> None:
        self.calls.append("terminate")
        self.terminated_with = exit_code
        if self.terminate_error:
            raise self.terminate_error

    def active_count(self) -> int:
        self.calls.append("active_count")
        if self.count_error:
            raise self.count_error
        value = self.active_series[min(self._active_index, len(self.active_series) - 1)]
        self._active_index += 1
        return value

    def wait_dead(self, timeout_s: float) -> bool:
        self.calls.append("wait_dead")
        value = self.dead_series[min(self._dead_index, len(self.dead_series) - 1)]
        self._dead_index += 1
        return value

    def close(self) -> None:
        self.calls.append("close")
        self.closed = True


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "host.sqlite")
    migrate_host(database, now="2026-12-26T20:00:00+00:00")
    return database


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def availability(db, clock):
    service = AvailabilityService(db, ttl_s=600, clock=lambda: __import__("datetime").datetime.now(
        __import__("datetime").timezone.utc))
    service.grant()
    return service


@pytest.fixture()
def ledger():
    return Ledger()


def make_guard(db, availability, ledger, jobs, worker, clock, *, store=None):
    guard = WindowsGuard(
        store=store or SessionStore(db),
        availability=availability,
        jobs=jobs,
        ledger=ledger,
        clock=clock,
        sleep=clock.sleep,
        now=lambda: "2026-12-26T20:00:00+00:00",
    )
    guard.start(worker=worker)
    return guard


def ready_guard(db, availability, ledger, clock, *, jobs=None, worker=None):
    jobs = jobs or FakeJobs()
    worker = worker or FakeWorker()
    guard = make_guard(db, availability, ledger, jobs, worker, clock)
    guard.acquire_lease("task-1")
    return guard, jobs, worker


def dispatch(guard, operation_id: str = "op-1"):
    return guard.dispatch(operation_id, {"action": "click"}, holder="task-1")


# -- 1-4: creation, assignment, flags, inheritance ------------------------

def test_worker_spawned_suspended_and_assigned_before_first_instruction(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    assert jobs.calls[:3] == ["create", "assign", "verify_assignment"]
    assert worker.sent == [], "nothing may reach the worker before containment is established"
    dispatch(guard)
    assert len(worker.sent) == 1, "the first request is sent only after containment"


def test_assignment_verified_by_is_process_in_job(db, availability, ledger, clock):
    jobs = FakeJobs(verify=False)
    guard, jobs, worker = ready_guard(db, availability, ledger, clock, jobs=jobs)
    assert "verify_assignment" in jobs.calls
    assert guard.state == QUARANTINED
    assert worker.sent == []


def test_breakaway_flags_are_not_set():
    assert PywinautoJobController.LIMIT_FLAGS == KILL_ON_JOB_CLOSE
    assert PywinautoJobController.breakaway_bits() == 0
    assert PywinautoJobController.LIMIT_FLAGS & BREAKAWAY_OK == 0
    assert PywinautoJobController.LIMIT_FLAGS & SILENT_BREAKAWAY_OK == 0


def test_job_handle_is_not_inherited():
    assert PywinautoJobController.INHERIT_HANDLES is False
    assert PywinautoJobController.creation_arguments()["inherit"] is False


# -- 5-7: fail closed -----------------------------------------------------

def test_job_creation_failure_quarantines_without_dispatch(db, availability, ledger, clock):
    jobs = FakeJobs(create_error=OSError("CreateJobObject failed"))
    guard, jobs, worker = ready_guard(db, availability, ledger, clock, jobs=jobs)
    assert guard.state == QUARANTINED
    assert guard.containment == CONTAINMENT_NONE
    assert worker.sent == []
    with pytest.raises(DesktopSuspect):
        dispatch(guard)
    assert worker.sent == [], "a quarantined session dispatches nothing"


def test_job_assignment_failure_quarantines(db, availability, ledger, clock):
    jobs = FakeJobs(assign_error=OSError("AssignProcessToJobObject failed"))
    guard, jobs, worker = ready_guard(db, availability, ledger, clock, jobs=jobs)
    assert guard.state == QUARANTINED
    assert worker.sent == []
    quarantines = ledger.of("host.session.quarantine")
    assert quarantines and "assignment" in str(quarantines[0]) or quarantines


def test_no_dispatch_while_containment_unverified(db, availability, ledger, clock):
    jobs = FakeJobs(verify=False)
    guard, jobs, worker = ready_guard(db, availability, ledger, clock, jobs=jobs)
    with pytest.raises(DesktopSuspect):
        dispatch(guard)
    assert worker.sent == []


# -- 8-11: whole-job termination -----------------------------------------

def test_worker_spawns_child_and_hangs_then_job_is_terminated(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.active_series = [2, 1, 0]
    jobs.dead_series = [False, False, True]
    outcome = guard.on_deadline("op-1")
    assert outcome.verified is True
    assert jobs.terminated_with == EXIT_CODE_TIMEOUT
    assert outcome.active == 0 and outcome.dead is True


def test_terminate_job_removes_worker_and_descendant(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.active_series = [3, 2, 1, 0]
    jobs.dead_series = [False, False, False, True]
    outcome = guard.on_deadline("op-1")
    assert outcome.verified is True
    assert outcome.active == 0
    assert outcome.attempts == 4
    assert jobs.closed is True, "the job handle closes only after the verification record"


def test_child_that_ignores_terminate_is_killed(db, availability, ledger, clock):
    # The job kill does not ask the child to cooperate: the count stays above
    # zero for a while and the loop keeps going rather than giving up early.
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.active_series = [1, 1, 1, 0]
    jobs.dead_series = [False, False, False, True]
    outcome = guard.on_deadline("op-1")
    assert outcome.verified is True
    assert outcome.attempts == 4


def test_job_object_kills_the_process_tree(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.active_series = [5, 3, 1, 0]
    jobs.dead_series = [False, False, False, True]
    outcome = guard.on_deadline("op-1")
    assert outcome.verified is True
    assert jobs.terminated_with == EXIT_CODE_TIMEOUT
    assert guard.state == RECOVERING


# -- 12-13: liveness is the wait handle, and the outcome is binary --------

def test_exit_code_259_is_not_treated_as_alive(db, availability, ledger, clock):
    # The worker's exit code is 259, which is also STILL_ACTIVE. The guard must
    # decide from the wait handle, and the fake says the handle never signals.
    worker = FakeWorker(exit_code=259)
    guard, jobs, worker = ready_guard(db, availability, ledger, clock, worker=worker)
    dispatch(guard)
    jobs.active_series = [1]
    jobs.dead_series = [False]
    outcome = guard.on_deadline("op-1")
    assert outcome.verified is False
    assert guard.state == QUARANTINED


@pytest.mark.parametrize("active,dead,expected", [
    ([0], [True], RECOVERING),
    ([1], [True], QUARANTINED),
    ([0], [False], QUARANTINED),
    ([2], [False], QUARANTINED),
])
def test_timeout_always_ends_dead_or_quarantined(db, availability, ledger, clock, active, dead, expected):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.active_series = active
    jobs.dead_series = dead
    outcome = guard.on_deadline("op-1")
    assert guard.state == expected
    assert outcome.state == expected
    assert guard.state in (RECOVERING, QUARANTINED)


# -- 14-16: quarantine ----------------------------------------------------

def test_failed_termination_leaves_session_quarantined(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.terminate_error = OSError("TerminateJobObject failed")
    outcome = guard.on_deadline("op-1")
    assert outcome.verified is False
    assert guard.state == QUARANTINED
    assert jobs.closed is False, "the backstop stays armed when termination failed"
    assert ledger.of("host.session.quarantine")


def test_kill_confirmed_before_next_dispatch(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.active_series = [1]
    jobs.dead_series = [False]
    guard.on_deadline("op-1")
    sent_before = len(worker.sent)
    with pytest.raises(DesktopSuspect):
        dispatch(guard, "op-2")
    assert len(worker.sent) == sent_before


def test_quarantine_survives_restart_until_recovery(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    jobs.active_series = [1]
    jobs.dead_series = [False]
    guard.on_deadline("op-1")
    assert guard.state == QUARANTINED

    # A new guard over the same store stands in for a restarted agent: the
    # quarantine is a row, so it is still there.
    fresh_jobs = FakeJobs()
    fresh_worker = FakeWorker()
    restarted = WindowsGuard(
        store=SessionStore(db), availability=availability, jobs=fresh_jobs,
        ledger=ledger, clock=clock, sleep=clock.sleep,
    )
    restarted.start(worker=fresh_worker)
    assert restarted.state == QUARANTINED
    restarted.acquire_lease("task-1")
    with pytest.raises(DesktopSuspect):
        restarted.dispatch("op-9", {"action": "click"}, holder="task-1")
    assert fresh_worker.sent == []


# -- 17-18: the record, and no retry -------------------------------------

def test_killed_action_leaves_recovery_record(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard, "op-7")
    jobs.active_series = [0]
    jobs.dead_series = [True]
    guard.on_deadline("op-7")
    suspect = ledger.of("host.session.suspect")
    terminated = ledger.of("host.session.terminated")
    assert suspect and suspect[0]["operation"] == "op-7"
    assert terminated and terminated[0]["operation"] == "op-7"
    assert terminated[0]["active"] == 0
    assert guard.state == RECOVERING


def test_unknown_effect_is_not_retried(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard, "op-3")
    assert len(worker.sent) == 1
    jobs.active_series = [0]
    jobs.dead_series = [True]
    guard.on_deadline("op-3")
    # The action is not re-sent, and the session does not go back to idle on its
    # own: recovery is an explicit step that resolves the outcome.
    assert len(worker.sent) == 1
    assert guard.state != IDLE


# -- the gate, beyond the inventory --------------------------------------

def test_dispatch_requires_a_lease(db, availability, ledger, clock):
    jobs, worker = FakeJobs(), FakeWorker()
    guard = make_guard(db, availability, ledger, jobs, worker, clock)
    with pytest.raises(PolicyDenied):
        guard.dispatch("op-1", {"action": "click"}, holder="task-1")
    assert worker.sent == []


def test_dispatch_refuses_a_foreign_lease_holder(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    with pytest.raises(PolicyDenied):
        guard.dispatch("op-1", {"action": "click"}, holder="task-2")
    assert worker.sent == []


def test_no_action_without_grant(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    availability.revoke("the owner locked the screen")
    with pytest.raises(PolicyDenied):
        dispatch(guard)
    assert worker.sent == []


def test_no_second_action_while_busy(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard, "op-1")
    with pytest.raises(DesktopSuspect):
        dispatch(guard, "op-2")
    assert len(worker.sent) == 1


def test_finish_returns_the_session_to_idle(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard, "op-1")
    guard.finish("op-1")
    assert guard.state == IDLE
    dispatch(guard, "op-2")
    assert len(worker.sent) == 2


def test_finish_refuses_a_different_operation(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard, "op-1")
    with pytest.raises(DesktopSuspect):
        guard.finish("op-other")


def test_a_deadline_does_not_apply_to_an_idle_session(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    with pytest.raises(DesktopSuspect):
        guard.on_deadline("op-1")


def test_the_session_never_starts_idle_without_containment(db, availability, ledger, clock):
    jobs = FakeJobs(create_error=OSError("denied"))
    guard = make_guard(db, availability, ledger, jobs, FakeWorker(), clock)
    assert guard.state == QUARANTINED
    assert guard.containment == CONTAINMENT_NONE


def test_a_verified_termination_can_recover_into_a_fresh_worker(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard, "op-1")
    jobs.active_series = [0]
    jobs.dead_series = [True]
    guard.on_deadline("op-1")
    assert guard.state == RECOVERING
    guard.resolve_recovery("the click landed; the receipt was written")
    fresh = FakeWorker(pid=5151)
    guard.recover(worker=fresh)
    assert guard.state == IDLE
    assert guard.containment == CONTAINMENT_JOB
    guard.acquire_lease("task-1")
    guard.dispatch("op-2", {"action": "click"}, holder="task-1")
    assert len(fresh.sent) == 1


def test_recovery_failure_quarantines(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard, "op-1")
    jobs.active_series = [0]
    jobs.dead_series = [True]
    guard.on_deadline("op-1")
    guard.resolve_recovery("the action did not land")
    jobs.create_error = OSError("no more jobs")
    guard.recover(worker=FakeWorker())
    assert guard.state == QUARANTINED


def test_the_verification_window_must_be_positive(db, availability, ledger, clock):
    with pytest.raises(ValueError):
        WindowsGuard(store=SessionStore(db), availability=availability, jobs=FakeJobs(),
                     ledger=ledger, clock=clock, sleep=clock.sleep,
                     verify_timeout_s=0)


# -- the suspended spawn --------------------------------------------------

def test_the_worker_is_spawned_suspended_with_no_breakaway_flag():
    from sovereign_twin.host.windows_jobs import (
        CREATE_BREAKAWAY_FROM_JOB,
        CREATE_SUSPENDED,
        PywinautoProcessLauncher,
    )

    assert PywinautoProcessLauncher.creation_flags() == CREATE_SUSPENDED
    assert PywinautoProcessLauncher.creation_flags() & CREATE_BREAKAWAY_FROM_JOB == 0
    assert PywinautoProcessLauncher.breakaway_bits() == 0


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the Linux refusal path")
def test_a_suspended_spawn_refuses_off_windows():
    from sovereign_twin.host.windows_jobs import PywinautoProcessLauncher

    with pytest.raises(HostUnavailable):
        PywinautoProcessLauncher().spawn(["notepad.exe"])


# -- I6: one lease holder, and the orphan ---------------------------------

def test_two_tasks_cannot_hold_lease(db, availability, ledger, clock):
    guard = ready_guard(db, availability, ledger, clock)[0]
    row = db.query_one("SELECT holder, owner_pid FROM host_desktop_lease WHERE id = 1")
    assert row["holder"] == "task-1"
    assert row["owner_pid"] == os.getpid()
    with pytest.raises(PolicyDenied):
        guard.acquire_lease("task-2")
    # The row is the constraint: id is pinned to 1, so a second live lease
    # cannot be written at all.
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO host_desktop_lease (id, holder, acquired_at, heartbeat_at) "
            "VALUES (2, 'task-2', 'x', 'x')"
        )
    assert guard.lease_holder == "task-1"


def test_orphaned_lease_released(db, availability, ledger, clock):
    first = ready_guard(db, availability, ledger, clock)[0]
    assert first.lease_holder == "task-1"
    # The process that held the lease is gone: the same row, another pid.
    first.leases.save("task-1", now="2026-12-26T20:00:00+00:00", owner_pid=os.getpid() + 1)

    fresh = WindowsGuard(store=SessionStore(db), availability=availability,
                         jobs=FakeJobs(), ledger=ledger, clock=clock, sleep=clock.sleep,
                         now=lambda: "2026-12-26T20:00:00+00:00")
    assert fresh.lease_holder == "task-1", "the lease survives a restart"
    fresh.start(worker=FakeWorker())          # recovery releases the orphan
    assert fresh.lease_holder is None
    assert "host.lease.orphaned" in ledger.types()
    assert db.query_one("SELECT holder FROM host_desktop_lease WHERE id = 1")["holder"] is None
    fresh.acquire_lease("task-2")
    assert fresh.lease_holder == "task-2"


# -- I7: no dispatch in an unsafe state -----------------------------------

@pytest.mark.parametrize("state", [SUSPECT, RECOVERING, QUARANTINED])
def test_no_dispatch_in_unsafe_states(db, availability, ledger, clock, state):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    guard._transition(state)
    with pytest.raises(DesktopSuspect):
        dispatch(guard)
    assert worker.sent == []


def test_no_second_action_while_suspect(db, availability, ledger, clock):
    guard, jobs, worker = ready_guard(db, availability, ledger, clock)
    dispatch(guard)
    guard.on_deadline("op-1")
    assert guard.state in (RECOVERING, QUARANTINED)
    with pytest.raises(DesktopSuspect):
        dispatch(guard, "op-2")
    assert len(worker.sent) == 1
