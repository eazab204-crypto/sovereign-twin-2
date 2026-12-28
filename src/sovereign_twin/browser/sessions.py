"""Browser session handles: states, bounds, ownership and atomic cleanup claims.

A per-action browser is the default and the only mode unless a workflow asks for
more. Multi-action work needs a handle, so the handle is explicit, bounded and
short lived: at most N actions or T seconds, whichever comes first, and no state
that survives a task.

Three things here are load bearing.

*The state machine.* ``OPEN`` to ``CLOSING`` to ``CLOSED``, with ``FAILED`` for a
browser that crashed and ``EXPIRED`` for a handle that ran past a bound. A handle
is never silently reopened: using one in any other state is a typed refusal.

*Ownership.* Every handle records the task that opened it and the identity of the
process that opened it, so a handle cannot be used by another task and cannot be
used after the opening process's pid has been reused.

*The cleanup claim.* A session that has to be cleaned by somebody else, because
its owner died, needs exactly one cleaner. The claim is a file whose contents are
published atomically by a hard link and whose exclusivity is an OS lock held for
the life of the claim. Time never transfers ownership: a claim held by a live
process with a matching identity stays owned however old it is, because nothing
here can fence an old claimant out of a browser process it can still signal.

The claim protocol is deliberately small: ``fcntl.flock`` or ``msvcrt.locking``,
``os.link``, ``os.open`` with ``O_EXCL``. No service, no daemon, no dependency.
"""

from __future__ import annotations

import atexit
import json
import os
import time
import uuid
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..errors import SovereignError
from ..processes import ProcessIdentity, identity_of, is_running, terminate_verified

OPEN = "OPEN"
CLOSING = "CLOSING"
CLOSED = "CLOSED"
FAILED = "FAILED"
EXPIRED = "EXPIRED"

DEFAULT_MAX_ACTIONS = 20
DEFAULT_MAX_SECONDS = 120
#: Hard caps on what a caller may ask for at open.
CAP_MAX_ACTIONS = 50
CAP_MAX_SECONDS = 600
#: How long a claim stays interesting before the sweep reports it as overdue.
DEFAULT_CLAIM_TTL_SECONDS = 300
#: Temp files older than this were abandoned before publication.
TEMP_GRACE_SECONDS = 120

SETTLED_STATES = frozenset({CLOSED, FAILED, EXPIRED})


class BrowserSessionError(SovereignError):
    """Base class for the deliberate session failures.

    The detail rides on the exception so a refusal can name the handle and the
    state it was in, rather than only that it refused.
    """

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail


class SessionUnknown(BrowserSessionError):
    """No handle with that id exists in this process."""


class SessionForeign(BrowserSessionError):
    """The handle belongs to another task."""


class SessionUnusable(BrowserSessionError):
    """The handle is in a state that does not allow use."""


class SessionExpired(SessionUnusable):
    """The handle ran past its action or time bound."""


class ClaimUnsupported(BrowserSessionError):
    """The state directory cannot publish a claim atomically."""


# -- the lock, per platform -------------------------------------------------

def _try_lock(fd: int) -> bool:
    """Take an exclusive non-blocking lock on the file, or report it is taken."""
    if os.name == "nt":  # pragma: no cover - exercised on the Windows runner
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fd: int) -> None:
    if os.name == "nt":  # pragma: no cover - exercised on the Windows runner
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


# -- the claim --------------------------------------------------------------

@dataclass
class Claim:
    """A held cleanup claim: the published file, the lock, and its record."""

    path: Path
    fd: int
    record: dict
    temp_path: Path | None = None
    released: bool = False

    def release(self) -> None:
        """Unlock, close, then unlink.

        The order is the opposite of the obvious one for a reason Windows made
        plain on the first CI run: a file with an open handle cannot be deleted
        (``WinError 32``), and a byte-range locked one certainly cannot. So the
        descriptor is released first and the names are removed after.
        """
        if self.released:
            return
        self.released = True
        _unlock(self.fd)
        try:
            os.close(self.fd)
        except OSError:
            pass
        for path in (self.path, self.temp_path):
            if path is None:
                continue
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass


@dataclass(frozen=True)
class ClaimOutcome:
    """What happened when one worker tried to own a session's cleanup."""

    status: str
    claim: Claim | None = None
    claimant: dict | None = None

    def as_dict(self) -> dict:
        return {"status": self.status, "claimant": self.claimant}


#: Statuses the claim manager can return.
ACQUIRED = "acquired"
RECOVERED = "recovered"
RECOVERED_INDETERMINATE = "recovered_indeterminate"
DEFERRED = "deferred"
INDETERMINATE = "claim_indeterminate"
LIVE_UNLOCKED = "claim_live_unlocked"
OVERDUE = "claim_overdue"
ABSENT = "absent"


class ClaimManager:
    """Publish, contend for and recover the cleanup claim of one session."""

    def __init__(self, directory: Path, *, ttl_seconds: int = DEFAULT_CLAIM_TTL_SECONDS) -> None:
        self.directory = Path(directory)
        self.ttl_seconds = int(ttl_seconds)

    # -- paths -------------------------------------------------------------
    def claim_path(self, handle_id: str) -> Path:
        return self.directory / f"{handle_id}.claim"

    def session_path(self, handle_id: str) -> Path:
        return self.directory / f"{handle_id}.session.json"

    # -- publication -------------------------------------------------------
    def acquire(self, handle_id: str, claimant: ProcessIdentity) -> ClaimOutcome:
        """Publish this worker's claim, or report who already owns the session.

        The lock is taken on the temp file before the claim name exists, and the
        name is published by a hard link of an already-written inode. So a claim
        name never exists without a live holder, and its contents are never
        observed half written.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.claim_path(handle_id)
        if path.exists():
            return self.recover(handle_id, claimant)
        tmp = self.directory / f"{handle_id}.claim.tmp.{uuid.uuid4().hex}"
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        if not _try_lock(fd):
            _close_and_unlink(fd, tmp)
            return ClaimOutcome(DEFERRED)
        record = _claim_record(claimant, self.ttl_seconds)
        try:
            os.write(fd, json.dumps(record).encode("utf-8"))
            os.fsync(fd)
            try:
                os.link(tmp, path)
            except FileExistsError:
                _close_and_unlink(fd, tmp)
                return ClaimOutcome(DEFERRED)
            except OSError as exc:
                _close_and_unlink(fd, tmp)
                raise ClaimUnsupported(
                    f"the state directory cannot publish a claim atomically: {exc}"
                ) from exc
        except OSError:
            _close_and_unlink(fd, tmp)
            raise
        # The temp name stays until the claim is released: Windows cannot delete a
        # file that still has an open handle, and the handle is what holds the
        # lock. The name is inert, and the sweep removes any temp older than the
        # grace window whose claim is gone.
        return ClaimOutcome(
            ACQUIRED,
            claim=Claim(path=path, fd=fd, record=record, temp_path=tmp),
            claimant=record,
        )

    # -- contention and recovery -------------------------------------------
    def recover(self, handle_id: str, claimant: ProcessIdentity) -> ClaimOutcome:
        """Try to take over an existing claim, deciding by lock and identity only."""
        path = self.claim_path(handle_id)
        try:
            fd = os.open(path, os.O_RDWR)
        except FileNotFoundError:
            return ClaimOutcome(ABSENT)
        except OSError:
            # A claim we cannot even open is a claim we cannot take: the holder's
            # lock denies it, so this worker defers.
            return ClaimOutcome(DEFERRED)
        if not _try_lock(fd):
            os.close(fd)
            record = _read_json(path)
            status = DEFERRED
            if record and _overdue(record, self.ttl_seconds):
                status = OVERDUE
            return ClaimOutcome(status, claimant=record)

        # We hold the lock, so no live process is holding this claim. Only now may
        # the file be touched: an empty claim (a record truncated by a writer that
        # died, or by anything else) cannot be locked on Windows, because msvcrt
        # locks a byte range and a range beyond the end of the file does not exist.
        # One byte is appended so the claim is lockable and therefore recoverable.
        if os.fstat(fd).st_size == 0:
            os.write(fd, b" ")
            os.fsync(fd)
        os.lseek(fd, 0, os.SEEK_SET)
        raw = os.read(fd, 64 * 1024)
        record = _parse_claim(raw)
        if record is not None:
            state = is_running(ProcessIdentity(
                pid=int(record["claimant_pid"]),
                create_time=float(record["claimant_create_time"]),
            ))
            if state == "running":
                # A live claimant whose identity still matches keeps ownership,
                # whatever the age of the claim. This branch is reachable only for
                # a claim written by hand or by an older implementation: the
                # protocol above cannot publish a name without holding the lock.
                _unlock(fd)
                os.close(fd)
                return ClaimOutcome(LIVE_UNLOCKED, claimant=record)
            outcome = RECOVERED
        else:
            outcome = RECOVERED_INDETERMINATE
        new_record = _claim_record(claimant, self.ttl_seconds)
        _write_in_place(fd, json.dumps(new_record).encode("utf-8"))
        return ClaimOutcome(outcome, claim=Claim(path=path, fd=fd, record=new_record),
                            claimant=new_record)


def _close_and_unlink(fd: int, path: Path) -> None:
    """Release a descriptor, then remove its name, in that order."""
    _unlock(fd)
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def _claim_record(claimant: ProcessIdentity, ttl_seconds: int) -> dict:
    return {
        "claimant_pid": claimant.pid,
        "claimant_create_time": claimant.create_time,
        "claimed_at": time.time(),
        "ttl_seconds": int(ttl_seconds),
        "token": uuid.uuid4().hex,
    }


def _write_in_place(fd: int, payload: bytes) -> None:
    """Rewrite the file without truncating it.

    Truncation would shrink the region an ``msvcrt`` lock covers, so the shorter
    record is padded with spaces instead. ``json.loads`` accepts trailing
    whitespace, so the padded file still parses.
    """
    os.lseek(fd, 0, os.SEEK_SET)
    size = os.fstat(fd).st_size
    os.write(fd, payload)
    if size > len(payload):
        os.write(fd, b" " * (size - len(payload)))
    os.fsync(fd)


def _parse_claim(raw: bytes) -> dict | None:
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(record, dict):
        return None
    if not isinstance(record.get("claimant_pid"), int):
        return None
    if not isinstance(record.get("claimant_create_time"), (int, float)):
        return None
    if not isinstance(record.get("token"), str):
        return None
    return record


def _overdue(record: dict | None, ttl_seconds: int) -> bool:
    if not record:
        return False
    try:
        claimed_at = float(record.get("claimed_at") or 0)
    except (TypeError, ValueError):
        return False
    return (time.time() - claimed_at) > float(record.get("ttl_seconds") or ttl_seconds)


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8").strip() or "null")
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


# -- handles ----------------------------------------------------------------

@dataclass
class Handle:
    """One bounded browser session, and everything needed to close it."""

    handle_id: str
    task_id: str
    owner: ProcessIdentity
    opened_at: float
    expires_at: float
    max_actions: int
    actions_used: int = 0
    state: str = OPEN
    browser: Any = None
    context: Any = None
    page: Any = None
    playwright: Any = None
    browser_pid: ProcessIdentity | None = None
    driver_pid: ProcessIdentity | None = None
    close_failures: list[str] = field(default_factory=list)

    @property
    def actions_left(self) -> int:
        return max(0, self.max_actions - self.actions_used)

    def as_dict(self) -> dict:
        return {
            "handle_id": self.handle_id,
            "task_id": self.task_id,
            "state": self.state,
            "opened_at": self.opened_at,
            "expires_at": self.expires_at,
            "actions_used": self.actions_used,
            "actions_left": self.actions_left,
            "max_actions": self.max_actions,
            "owner": self.owner.as_dict(),
            "browser_pid": self.browser_pid.as_dict() if self.browser_pid else None,
            "driver_pid": self.driver_pid.as_dict() if self.driver_pid else None,
            "close_failures": list(self.close_failures),
        }

    def session_record(self) -> dict:
        return {
            "handle_id": self.handle_id,
            "task_id": self.task_id,
            "owner_pid": self.owner.pid,
            "owner_create_time": self.owner.create_time,
            "opened_at": self.opened_at,
            "expires_at": self.expires_at,
            "state": self.state,
            "browser": self.browser_pid.as_dict() if self.browser_pid else None,
            "driver": self.driver_pid.as_dict() if self.driver_pid else None,
        }


def _identity_or_none(value: Any) -> ProcessIdentity | None:
    if isinstance(value, ProcessIdentity):
        return value
    if isinstance(value, int):
        try:
            return identity_of(value)
        except SovereignError:
            return None
    return None


#: Registries that must be closed at interpreter exit.
_REGISTRIES: "weakref.WeakSet[SessionRegistry]" = weakref.WeakSet()


@atexit.register
def _close_everything_at_exit() -> None:  # pragma: no cover - runs at exit
    for registry in list(_REGISTRIES):
        registry.close_all_best_effort()


class SessionRegistry:
    """The handles of one process, their bounds, and the orphan sweep."""

    def __init__(self, directory: Path | str, *,
                 max_actions: int = DEFAULT_MAX_ACTIONS,
                 max_seconds: int = DEFAULT_MAX_SECONDS,
                 task_active: Callable[[str], bool] | None = None,
                 claim_ttl_seconds: int = DEFAULT_CLAIM_TTL_SECONDS) -> None:
        self.directory = Path(directory)
        self.max_actions = int(max_actions)
        self.max_seconds = int(max_seconds)
        self.task_active = task_active
        self.claims = ClaimManager(self.directory, ttl_seconds=claim_ttl_seconds)
        self._handles: dict[str, Handle] = {}
        _REGISTRIES.add(self)

    # -- opening -----------------------------------------------------------
    def open(self, task_id: str, *, launch: Callable[[], dict], max_actions: int | None = None,
             max_seconds: int | None = None) -> Handle:
        """Open one handle. ``launch`` returns the objects the handle owns.

        ``launch`` must return a dict with ``browser``, ``context``, ``page`` and
        optionally ``playwright`` and ``browser_pid``. Keeping it a callable means
        this module never imports Playwright, and a test can drive the whole state
        machine without a browser.
        """
        actions = min(int(max_actions or self.max_actions), CAP_MAX_ACTIONS)
        seconds = min(int(max_seconds or self.max_seconds), CAP_MAX_SECONDS)
        owner = identity_of(os.getpid())
        handle_id = uuid.uuid4().hex[:16]
        resources = launch()
        browser_pid = _identity_or_none(resources.get("browser_pid"))
        driver_pid = _identity_or_none(resources.get("driver_pid"))
        handle = Handle(
            handle_id=handle_id, task_id=task_id, owner=owner, opened_at=time.time(),
            expires_at=time.time() + seconds, max_actions=actions,
            browser=resources.get("browser"), context=resources.get("context"),
            page=resources.get("page"), playwright=resources.get("playwright"),
            browser_pid=browser_pid if isinstance(browser_pid, ProcessIdentity) else None,
        )
        self._handles[handle_id] = handle
        self._write_record(handle)
        return handle

    def handles(self) -> list[dict]:
        """Every handle this process knows about, in the order it opened them."""
        return [handle.as_dict() for handle in self._handles.values()]

    # -- using -------------------------------------------------------------
    def require(self, handle_id: str, task_id: str) -> Handle:
        """The handle, if this task may use it right now. Otherwise a refusal."""
        handle = self._handles.get(str(handle_id))
        if handle is None:
            raise SessionUnknown(
                "no browser session with that handle: it was closed, or it belonged to "
                "another process",
                handle_id=handle_id,
            )
        if handle.task_id != task_id:
            raise SessionForeign(
                "this browser session belongs to another task; a handle is not transferable",
                handle_id=handle_id,
            )
        if handle.state in SETTLED_STATES:
            error = SessionExpired if handle.state == EXPIRED else SessionUnusable
            raise error(
                f"the browser session is {handle.state}", handle_id=handle_id, state=handle.state,
            )
        if handle.state != OPEN:
            raise SessionUnusable(
                f"the browser session is {handle.state}", handle_id=handle_id, state=handle.state,
            )
        if is_running(handle.owner) != "running":
            self._settle(handle, FAILED, "the opening process is gone")
            raise SessionUnusable(
                "the process that opened this session is gone", handle_id=handle_id, state=FAILED,
            )
        if time.time() > handle.expires_at or handle.actions_left <= 0:
            self._settle(handle, EXPIRED, "the session ran past its bound")
            raise SessionExpired(
                "the browser session ran past its action or time bound",
                handle_id=handle_id, actions_left=handle.actions_left,
                expires_at=handle.expires_at,
            )
        return handle

    def consume(self, handle: Handle) -> None:
        """Count one action against the handle, and expire it when the budget ends."""
        handle.actions_used += 1
        if handle.actions_left <= 0:
            self._settle(handle, EXPIRED, "the action budget is spent")

    def fail(self, handle: Handle, reason: str) -> None:
        """A crash is a fact to report, not a condition to retry."""
        self._settle(handle, FAILED, reason)

    # -- closing -----------------------------------------------------------
    def close(self, handle_id: str, task_id: str) -> dict:
        handle = self._handles.get(str(handle_id))
        if handle is None:
            raise SessionUnknown("no browser session with that handle", handle_id=handle_id)
        if handle.task_id != task_id:
            raise SessionForeign(
                "this browser session belongs to another task", handle_id=handle_id,
            )
        return self._settle(handle, CLOSED, None)

    def _settle(self, handle: Handle, state: str, reason: str | None) -> dict:
        if handle.state in SETTLED_STATES and handle.state != OPEN:
            return handle.as_dict()
        handle.state = CLOSING
        failures: list[str] = []
        for name in ("page", "context", "browser", "playwright"):
            resource = getattr(handle, name, None)
            if resource is None:
                continue
            try:
                if name == "playwright":
                    resource.stop()
                else:
                    resource.close()
            except Exception as exc:  # noqa: BLE001 - cleanup must not mask the failure
                failures.append(f"{name}: {type(exc).__name__}: {exc}")
        handle.close_failures = failures
        handle.page = handle.context = handle.browser = handle.playwright = None
        handle.state = state
        self._write_record(handle)
        return handle.as_dict()

    def close_all_best_effort(self) -> None:
        """The atexit net. It cannot run on SIGKILL, which is why the sweep exists."""
        for handle in list(self._handles.values()):
            if handle.state not in SETTLED_STATES:
                try:
                    self._settle(handle, CLOSED, "interpreter exit")
                except Exception:  # noqa: BLE001
                    pass

    # -- records -----------------------------------------------------------
    def _write_record(self, handle: Handle) -> None:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.claims.session_path(handle.handle_id)
            if handle.state in SETTLED_STATES and handle.state != OPEN:
                path.unlink(missing_ok=True)
                return
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(handle.session_record(), sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            # A record that cannot be written must not stop a browser action; the
            # sweep simply has less to go on, and the atexit net still applies.
            pass

    # -- the sweep ---------------------------------------------------------
    def sweep(self) -> dict:
        """Find sessions whose owner is gone, and clean exactly one per claim."""
        self.directory.mkdir(parents=True, exist_ok=True)
        claimant = identity_of(os.getpid())
        outcomes: list[dict] = []
        for path in sorted(self.directory.glob("*.session.json")):
            handle_id = path.name[: -len(".session.json")]
            outcomes.append(self._sweep_one(handle_id, path, claimant))
        outcomes.extend(self._sweep_temp_files())
        outcomes.extend(self._sweep_orphan_claims(claimant))
        return {"swept": len(outcomes), "outcomes": outcomes,
                "cleaned": sum(1 for o in outcomes if o.get("outcome") == "cleaned")}

    def _sweep_one(self, handle_id: str, path: Path, claimant: ProcessIdentity) -> dict:
        live = self._handles.get(handle_id)
        if live is not None and live.state not in SETTLED_STATES:
            # Ours and in use: no claim is needed for our own session.
            return {"handle_id": handle_id, "outcome": "in_use"}

        claim_outcome = self.claims.acquire(handle_id, claimant)
        if claim_outcome.claim is None:
            return {"handle_id": handle_id, "outcome": claim_outcome.status,
                    "claimant": claim_outcome.claimant}
        claim = claim_outcome.claim
        try:
            record = _read_json(path)
            if record is None:
                return {"handle_id": handle_id, "outcome": "session_indeterminate",
                        "claim": claim_outcome.status}
            owner = ProcessIdentity(pid=int(record["owner_pid"]),
                                    create_time=float(record["owner_create_time"]))
            owner_state = is_running(owner)
            active_task = True
            if self.task_active is not None:
                try:
                    active_task = bool(self.task_active(str(record.get("task_id") or "")))
                except Exception:  # noqa: BLE001 - an unknown task state is not evidence of death
                    active_task = True
            if owner_state == "running" and active_task:
                # The owner is alive and its task is still active: this is not an
                # orphan, and holding the claim must not become permission to end it.
                return {"handle_id": handle_id, "outcome": "still_owned",
                        "owner": owner.as_dict()}
            terminated = []
            for key in ("browser", "driver"):
                identity = record.get(key)
                if isinstance(identity, dict) and "pid" in identity:
                    terminated.append(terminate_verified(ProcessIdentity(
                        pid=int(identity["pid"]),
                        create_time=float(identity["create_time"]),
                        exe=identity.get("exe"),
                    )))
            path.unlink(missing_ok=True)
            return {"handle_id": handle_id, "outcome": "cleaned",
                    "claim": claim_outcome.status, "terminated": terminated,
                    "owner_state": owner_state}
        finally:
            claim.release()

    def _sweep_temp_files(self) -> list[dict]:
        removed: list[dict] = []
        cutoff = time.time() - TEMP_GRACE_SECONDS
        for path in self.directory.glob("*.claim.tmp.*"):
            handle_id = path.name.split(".claim.tmp.", 1)[0]
            if self.claims.claim_path(handle_id).exists():
                continue  # a live claim's temp name is not abandoned
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)
                    removed.append({"outcome": "temp_removed", "path": path.name})
            except OSError:
                continue
        return removed

    def _sweep_orphan_claims(self, claimant: ProcessIdentity) -> list[dict]:
        """A claim whose session record is gone is itself the leftover."""
        outcomes: list[dict] = []
        for path in sorted(self.directory.glob("*.claim")):
            handle_id = path.name[: -len(".claim")]
            if self.claims.session_path(handle_id).exists():
                continue
            outcome = self.claims.recover(handle_id, claimant)
            if outcome.claim is not None:
                outcome.claim.release()
                outcomes.append({"handle_id": handle_id, "outcome": "orphan_claim_removed"})
            else:
                outcomes.append({"handle_id": handle_id, "outcome": outcome.status})
        return outcomes
