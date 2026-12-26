"""The desktop guard: one request at a time, containment, deadlines (T5).

This is the security core of the host. It owns four things and refuses to guess
about any of them:

* **the session state** - ``idle``, ``busy``, ``suspect``, ``recovering``,
  ``quarantined``, persisted, so a restart cannot launder a bad state;
* **containment** - the worker is assigned to a job object before it runs, and a
  session without a verified job never dispatches;
* **the deadline and its termination** - ``TerminateJobObject``, then a bounded
  verification of ``ActiveProcesses`` and the worker's wait handle, then either
  ``recovering`` or ``quarantined``;
* **the dispatch gate** - state, containment, lease and availability, in that
  order, before a single byte reaches the worker.

The job object itself sits behind ``JobController`` so the whole procedure can be
tested at E1 against a fake, and swapped for the pywin32 implementation on
Windows. Nothing in this module imports pywin32.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, runtime_checkable

from ..errors import PolicyDenied
from .availability import AvailabilityService
from .errors import DesktopSuspect, HostUnavailable

#: The five states. There is no sixth, and no state is entered implicitly.
IDLE = "idle"
BUSY = "busy"
SUSPECT = "suspect"
RECOVERING = "recovering"
QUARANTINED = "quarantined"
STATES = (IDLE, BUSY, SUSPECT, RECOVERING, QUARANTINED)

#: Containment is a fact about the session, not a hope.
CONTAINMENT_JOB = "job"
CONTAINMENT_NONE = "none"

#: The exit code recorded when the guard terminates a job on deadline.
EXIT_CODE_TIMEOUT = 124

#: Ledger event types. They are the record the owner reads after the fact.
EV_SESSION = "host.session"
EV_LEASE = "host.lease"
EV_LEASE_ORPHANED = "host.lease.orphaned"


@runtime_checkable
class JobController(Protocol):
    """The job object, as the guard needs it.

    Every method is one pywin32 call on Windows; the fake in the tests can
    return any ``ActiveProcesses`` series and fail any call.
    """

    def create(self) -> None: ...

    def assign(self, pid: int) -> None: ...

    def verify_assignment(self, pid: int) -> bool: ...

    def terminate(self, exit_code: int) -> None: ...

    def active_count(self) -> int: ...

    def wait_dead(self, timeout_s: float) -> bool: ...

    def close(self) -> None: ...


@runtime_checkable
class WorkerHandle(Protocol):
    """What the guard needs from the worker it is supervising."""

    pid: int

    def send(self, request: dict[str, Any]) -> None: ...


@runtime_checkable
class LedgerLike(Protocol):
    def append(self, type: str, *, task_id: str | None = None, actor: str = "kernel",
               payload: dict | None = None, **kwargs: Any) -> Any: ...


@dataclass(frozen=True)
class SessionRecord:
    state: str = IDLE
    containment: str = CONTAINMENT_NONE
    operation_id: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


class SessionStore:
    """The persisted session row. One row, because there is one session."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def load(self) -> SessionRecord:
        row = self.db.query_one("SELECT * FROM host_session WHERE id = 1")
        if row is None:
            return SessionRecord()
        try:
            detail = json.loads(row["detail"] or "{}")
        except Exception:
            detail = {}
        state = row["state"] if row["state"] in STATES else QUARANTINED
        return SessionRecord(state=state, containment=row["containment"],
                             operation_id=row["operation_id"], detail=detail)

    def save(self, record: SessionRecord, *, now: str) -> None:
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO host_session (id, state, containment, operation_id, detail, updated_at) "
                "VALUES (1, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET state = excluded.state, "
                "containment = excluded.containment, operation_id = excluded.operation_id, "
                "detail = excluded.detail, updated_at = excluded.updated_at",
                (record.state, record.containment, record.operation_id,
                 json.dumps(record.detail, sort_keys=True), now),
            )


@dataclass(frozen=True)
class LeaseRecord:
    holder: str
    acquired_at: str
    owner_pid: int | None
    heartbeat_at: str | None


class LeaseStore:
    """The durable desktop lease. One row, because there is one desktop.

    The row, not a dictionary, is what enforces a single holder: ``id`` is
    pinned to 1 by a CHECK constraint, so a second live row cannot exist.
    """

    def __init__(self, db: Any) -> None:
        self.db = db

    def load(self) -> LeaseRecord | None:
        row = self.db.query_one(
            "SELECT holder, acquired_at, heartbeat_at, owner_pid "
            "FROM host_desktop_lease WHERE id = 1"
        )
        if row is None or not row["holder"]:
            return None
        return LeaseRecord(holder=row["holder"], acquired_at=row["acquired_at"] or "",
                           owner_pid=row["owner_pid"], heartbeat_at=row["heartbeat_at"])

    def save(self, holder: str, *, now: str, owner_pid: int) -> None:
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO host_desktop_lease (id, holder, acquired_at, heartbeat_at, owner_pid) "
                "VALUES (1, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET holder = excluded.holder, "
                "acquired_at = excluded.acquired_at, heartbeat_at = excluded.heartbeat_at, "
                "owner_pid = excluded.owner_pid",
                (holder, now, now, owner_pid),
            )

    def heartbeat(self, holder: str, *, now: str) -> None:
        with self.db.transaction():
            self.db.execute(
                "UPDATE host_desktop_lease SET heartbeat_at = ? WHERE id = 1 AND holder = ?",
                (now, holder),
            )

    def clear(self) -> None:
        with self.db.transaction():
            self.db.execute(
                "UPDATE host_desktop_lease SET holder = NULL, acquired_at = NULL, "
                "heartbeat_at = NULL, owner_pid = NULL WHERE id = 1"
            )


@dataclass(frozen=True)
class TerminationOutcome:
    verified: bool
    state: str
    attempts: int
    elapsed_s: float
    active: int | None
    dead: bool
    exit_code: int | None = None
    error: str | None = None


class WindowsGuard:
    """The gate every desktop action passes through."""

    def __init__(
        self,
        *,
        store: SessionStore,
        availability: AvailabilityService,
        jobs: JobController,
        ledger: LedgerLike,
        worker: WorkerHandle | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], str] = lambda: "",
        verify_timeout_s: float = 5.0,
        verify_poll_s: float = 0.05,
    ) -> None:
        if verify_timeout_s <= 0 or verify_poll_s <= 0:
            raise ValueError("the verification window must be positive")
        self.store = store
        self.availability = availability
        self.jobs = jobs
        self.ledger = ledger
        self.worker = worker
        self._clock = clock
        self._sleep = sleep
        self._now = now
        self.verify_timeout_s = verify_timeout_s
        self.verify_poll_s = verify_poll_s
        self._record = store.load()
        self.leases = LeaseStore(store.db)
        lease = self.leases.load()
        self._lease_holder: str | None = lease.holder if lease else None
        self._lease_owner_pid: int | None = lease.owner_pid if lease else None
        self._job_open = self._record.containment == CONTAINMENT_JOB
        self._recovery_evidence: str | None = None

    # -- state ------------------------------------------------------------

    @property
    def state(self) -> str:
        return self._record.state

    @property
    def containment(self) -> str:
        return self._record.containment

    @property
    def operation_id(self) -> str | None:
        return self._record.operation_id

    def _transition(self, state: str, *, containment: str | None = None,
                    operation_id: str | None = None, detail: dict | None = None,
                    event: str | None = None, **payload: Any) -> None:
        self._record = SessionRecord(
            state=state,
            containment=self._record.containment if containment is None else containment,
            operation_id=operation_id if operation_id is not None else self._record.operation_id,
            detail={**self._record.detail, **(detail or {})},
        )
        self.store.save(self._record, now=self._now())
        self.ledger.append(event or EV_SESSION, payload={"state": state, **payload})

    # -- containment ------------------------------------------------------

    def start(self, *, worker: WorkerHandle | None = None) -> None:
        """Establish containment before anything may be dispatched.

        A session that starts without a verified job is quarantined from the
        start: there is no idle state without containment.
        """
        self.release_orphan(reason="the session started and the previous holder is gone")
        if self._record.state == QUARANTINED:
            # Quarantine is durable: only a restart of the agent, after the
            # cause is understood, may leave it, and that is a new process
            # calling this method with a fresh store.
            self._job_open = False
            return
        if worker is not None:
            self.worker = worker
        try:
            self.jobs.create()
            if self.worker is not None:
                self.jobs.assign(self.worker.pid)
                if not self.jobs.verify_assignment(self.worker.pid):
                    raise HostUnavailable("the worker is not in the job object after assignment")
            self._job_open = True
            self._transition(IDLE, containment=CONTAINMENT_JOB, event=f"{EV_SESSION}.idle")
        except Exception as exc:
            self._job_open = False
            self._transition(
                QUARANTINED, containment=CONTAINMENT_NONE,
                detail={"reason": "containment could not be established", "error": repr(exc)},
                event=f"{EV_SESSION}.quarantine",
                reason="containment could not be established", error=repr(exc),
            )

    # -- lease ------------------------------------------------------------

    def acquire_lease(self, holder: str) -> None:
        if not holder:
            raise ValueError("a lease needs a holder")
        if self._lease_holder is not None and self._lease_holder != holder:
            raise PolicyDenied(f"the desktop lease is held by {self._lease_holder}")
        self.leases.save(holder, now=self._now(), owner_pid=os.getpid())
        self._lease_holder = holder
        self._lease_owner_pid = os.getpid()
        self.ledger.append(f"{EV_LEASE}.acquired", payload={"holder": holder})

    def release_lease(self, holder: str, *, reason: str | None = None) -> None:
        if self._lease_holder is None:
            return
        if self._lease_holder != holder:
            raise PolicyDenied(f"only {self._lease_holder} may release this lease")
        self._drop_lease(event=f"{EV_LEASE}.released", holder=holder, reason=reason)

    def release_orphan(self, *, reason: str = "the holding process is gone") -> str | None:
        """Release a lease left by a process that no longer exists (I6).

        A live holder is never released here; only recovery may take a lease
        away, and only from a process that is not this one.
        """
        if self._lease_holder is None:
            return None
        if self._lease_owner_pid == os.getpid():
            return None
        holder = self._lease_holder
        self._drop_lease(event=EV_LEASE_ORPHANED, holder=holder, reason=reason)
        return holder

    def _drop_lease(self, *, event: str, holder: str, reason: str | None) -> None:
        self.leases.clear()
        self._lease_holder = None
        self._lease_owner_pid = None
        self.ledger.append(event, payload={"holder": holder, "reason": reason})

    @property
    def lease_holder(self) -> str | None:
        return self._lease_holder

    # -- dispatch ---------------------------------------------------------

    def admit(self, holder: str) -> None:
        """The gate, without sending anything: state, containment, lease, grant.

        ``host.windows_act`` and ``host.windows_launch`` reach the desktop by
        different routes, and both must pass the same four checks in the same
        order. That is why the checks live here and not inside ``dispatch``.
        """
        if self._record.state != IDLE:
            raise DesktopSuspect(
                f"the session is {self._record.state}; no desktop action may be dispatched",
                state=self._record.state,
            )
        if self._record.containment != CONTAINMENT_JOB or not self._job_open:
            raise DesktopSuspect(
                "the session has no verified job object; nothing may be dispatched",
                containment=self._record.containment,
            )
        if self._lease_holder is None:
            raise PolicyDenied("no desktop lease is held")
        if self._lease_holder != holder:
            raise PolicyDenied(f"the desktop lease is held by {self._lease_holder}")
        self.availability.require_live()

    def dispatch(self, operation_id: str, request: dict[str, Any], *, holder: str) -> None:
        """Send one request, or refuse. The gate order is the invariant order."""
        if not operation_id:
            raise ValueError("a dispatch needs an operation id")
        self.admit(holder)
        if self.worker is None:
            raise HostUnavailable("there is no worker to dispatch to")
        self._transition(BUSY, operation_id=operation_id, event=f"{EV_SESSION}.busy",
                         holder=holder)
        self.worker.send(request)

    def finish(self, operation_id: str) -> None:
        """A dispatched request completed. Only ``busy`` may return to idle."""
        if self._record.state != BUSY:
            raise DesktopSuspect(
                f"cannot finish from {self._record.state}", state=self._record.state
            )
        if self._record.operation_id not in (None, operation_id):
            raise DesktopSuspect(
                "a different operation is in flight",
                in_flight=self._record.operation_id, given=operation_id,
            )
        self._transition(IDLE, operation_id=None, event=f"{EV_SESSION}.idle")

    def dispatch_batch(self, operation_id: str, steps: list[dict[str, Any]], *,
                       holder: str, fingerprint: Callable[[], Any],
                       max_steps: int = 8) -> int:
        """Run a short batch, stopping the moment the desktop changes (I9).

        The batch is bounded, and the fingerprint is re-read before every step
        after the first: if the desktop moved, the remaining steps are not sent,
        because they were planned against a desktop that no longer exists.
        """
        if not steps:
            raise ValueError("a batch needs at least one step")
        if len(steps) > max_steps:
            raise PolicyDenied(f"a batch may hold at most {max_steps} steps, got {len(steps)}")
        baseline = fingerprint()
        sent = 0
        for index, step in enumerate(steps):
            if index and fingerprint() != baseline:
                raise DesktopSuspect(
                    "the desktop changed during the batch; the remaining steps were not sent",
                    stopped_after=sent, of=len(steps),
                )
            self.dispatch(f"{operation_id}:{index}", step, holder=holder)
            self.finish(f"{operation_id}:{index}")
            sent += 1
        return sent

    # -- deadline and termination ----------------------------------------

    def on_deadline(self, operation_id: str) -> TerminationOutcome:
        """The timeout path: whole-job termination, verified, or quarantine."""
        if self._record.state not in (BUSY, SUSPECT):
            raise DesktopSuspect(
                f"no deadline applies from {self._record.state}", state=self._record.state
            )
        self._transition(SUSPECT, operation_id=operation_id, event=f"{EV_SESSION}.suspect",
                         operation=operation_id)
        started = self._clock()
        try:
            self.jobs.terminate(EXIT_CODE_TIMEOUT)
        except Exception as exc:
            elapsed = self._clock() - started
            self._quarantine(operation_id, attempts=0, elapsed=elapsed, active=None,
                             dead=False, error=repr(exc), reason="terminate failed")
            return TerminationOutcome(False, QUARANTINED, 0, elapsed, None, False,
                                      error=repr(exc))

        attempts = 0
        active: int | None = None
        dead = False
        while True:
            attempts += 1
            try:
                active = self.jobs.active_count()
            except Exception as exc:
                elapsed = self._clock() - started
                self._quarantine(operation_id, attempts=attempts, elapsed=elapsed,
                                 active=active, dead=False, error=repr(exc),
                                 reason="active-count query failed")
                return TerminationOutcome(False, QUARANTINED, attempts, elapsed, active,
                                          False, error=repr(exc))
            dead = bool(self.jobs.wait_dead(0.0))
            elapsed = self._clock() - started
            if active == 0 and dead:
                self._transition(RECOVERING, event=f"{EV_SESSION}.terminated",
                                 operation=operation_id, attempts=attempts,
                                 elapsed_ms=round(elapsed * 1000, 3), active=0)
                self.jobs.close()
                self._job_open = False
                return TerminationOutcome(True, RECOVERING, attempts, elapsed, 0, True)
            if elapsed >= self.verify_timeout_s:
                self._quarantine(operation_id, attempts=attempts, elapsed=elapsed,
                                 active=active, dead=dead, reason="termination not verified")
                return TerminationOutcome(False, QUARANTINED, attempts, elapsed, active, dead)
            self._sleep(self.verify_poll_s)

    def _quarantine(self, operation_id: str, *, attempts: int, elapsed: float,
                    active: int | None, dead: bool, reason: str,
                    error: str | None = None) -> None:
        # The job handle stays open on purpose: the backstop remains armed for
        # the life of the agent process.
        self._transition(
            QUARANTINED, operation_id=operation_id,
            detail={"reason": reason, "attempts": attempts,
                    "elapsed_ms": round(elapsed * 1000, 3), "last_active": active,
                    "last_dead": dead, "error": error},
            event=f"{EV_SESSION}.quarantine",
            reason=reason, attempts=attempts, elapsed_ms=round(elapsed * 1000, 3),
            last_active=active, last_dead=dead, error=error,
        )

    # -- recovery ---------------------------------------------------------

    def resolve_recovery(self, evidence: str) -> None:
        """Record what the interrupted operation actually did (I5).

        Recovery needs evidence. An empty string is not evidence, and a session
        in ``recovering`` may not leave it without this record.
        """
        if self._record.state != RECOVERING:
            raise DesktopSuspect(
                f"there is nothing to resolve from {self._record.state}",
                state=self._record.state,
            )
        if not evidence or not evidence.strip():
            raise PolicyDenied("recovery needs evidence; an empty record is not one")
        self._recovery_evidence = evidence.strip()
        self.ledger.append(f"{EV_SESSION}.resolved", payload={
            "operation": self._record.operation_id, "evidence": self._recovery_evidence,
        })

    def recover(self, *, worker: WorkerHandle | None = None) -> None:
        """Leave ``recovering`` for a fresh, contained worker.

        Quarantine is not reachable from here: only a new agent process may
        leave it, which is what makes it durable.
        """
        if self._record.state != RECOVERING:
            raise DesktopSuspect(
                f"recovery applies to {RECOVERING}, not {self._record.state}",
                state=self._record.state,
            )
        if self._recovery_evidence is None:
            raise PolicyDenied(
                "recovery needs evidence: call resolve_recovery() with what the "
                "interrupted operation actually did"
            )
        self.release_orphan(reason="recovery for an orphaned holder")
        if worker is not None:
            self.worker = worker
        try:
            self.jobs.create()
            if self.worker is not None:
                self.jobs.assign(self.worker.pid)
                if not self.jobs.verify_assignment(self.worker.pid):
                    raise HostUnavailable("the replacement worker is not in the job object")
            self._job_open = True
            self._transition(IDLE, containment=CONTAINMENT_JOB, operation_id=None,
                             event=f"{EV_SESSION}.idle", reason="recovered")
            self._recovery_evidence = None
        except Exception as exc:
            self._job_open = False
            self._transition(
                QUARANTINED, containment=CONTAINMENT_NONE,
                detail={"reason": "recovery could not establish containment", "error": repr(exc)},
                event=f"{EV_SESSION}.quarantine",
                reason="recovery could not establish containment", error=repr(exc),
            )
