"""A job object per launch, so a launched tree is contained by the OS.

``processes.snapshot_tree`` finds a tree by walking live parent links, and a
grandchild whose parent exits re-parents and drops out of that walk. This module
puts the launched process into its own job object before it executes a single
instruction, so membership is a fact the OS keeps rather than a fact we infer
from parent links.

Everything here reuses what the host already trusts: ``PywinautoJobController``
for the job object and ``PywinautoProcessLauncher`` for the suspended spawn, both
of which already carry the properties the worker's own containment depends on
(KILL_ON_JOB_CLOSE, no breakaway flag, a non-inheritable handle, and the order
spawn, assign, verify, resume). What is new is one job per launch instead of one
per worker, and a pid list read back from it.

The failure rule: if the process cannot be assigned to its job, it is terminated
while still suspended and the launch is reported as failed. Nothing half-contained
is ever left running.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import HostUnavailable
from .windows_jobs import (
    BREAKAWAY_OK,
    CREATE_BREAKAWAY_FROM_JOB,
    CREATE_SUSPENDED,
    KILL_ON_JOB_CLOSE,
    LIMIT_FLAGS,
    SILENT_BREAKAWAY_OK,
    PywinautoJobController,
    PywinautoProcessLauncher,
)


class LaunchContainmentError(HostUnavailable):
    """The process could not be put into its job, so the launch was refused."""


def available() -> bool:
    """Whether a per-launch job object can be created here."""
    try:
        import win32job  # noqa: F401
        import win32process  # noqa: F401
    except Exception:
        return False
    return True


def _process_ids(info: Any) -> list[int]:
    """The pid list out of whatever shape pywin32 hands back.

    pywin32 returns a tuple for ``JobObjectBasicProcessIdList`` (a count and the
    listed pids), not the dict the other information classes return, and it sizes
    the tuple by the number of assigned processes while filling only the listed
    ones. Both shapes are handled here, and the leading count is dropped when the
    tuple is flat, because the count is not a pid.
    """
    if isinstance(info, dict):
        listed = info.get("ProcessIdList") or ()
        return [int(pid) for pid in listed if int(pid)]
    if not isinstance(info, (list, tuple)):
        return []
    if len(info) >= 2 and isinstance(info[1], (list, tuple)):
        return [int(pid) for pid in info[1] if int(pid)]
    ints = [int(part) for part in info if isinstance(part, int)]
    if ints and len(ints) - 1 == ints[0]:
        ints = ints[1:]
    return [pid for pid in ints if pid]


@dataclass(frozen=True)
class LaunchLimits:
    """The job's limits, in one place so a test can assert on them."""

    limit_flags: int = LIMIT_FLAGS
    creation_flags: int = CREATE_SUSPENDED

    @property
    def breakaway_bits(self) -> int:
        return (self.limit_flags | self.creation_flags) & (
            BREAKAWAY_OK | SILENT_BREAKAWAY_OK | CREATE_BREAKAWAY_FROM_JOB
        )

    def as_dict(self) -> dict:
        return {
            "limit_flags": self.limit_flags,
            "creation_flags": self.creation_flags,
            "kill_on_job_close": bool(self.limit_flags & KILL_ON_JOB_CLOSE),
            "breakaway_bits": self.breakaway_bits,
        }


class LaunchJob:
    """One launch's job object: create it, put the process in it, end it."""

    def __init__(self, *, controller: Any = None, launcher: Any = None) -> None:
        self.controller = controller or PywinautoJobController()
        self.launcher = launcher or PywinautoProcessLauncher()
        self.pid: int | None = None
        self._spawned: Any = None
        self.closed = False

    # -- the limits, without Windows ---------------------------------------
    limits = LaunchLimits()

    # -- the launch --------------------------------------------------------
    def start(self, command: list[str]) -> int:
        """Create the job, spawn suspended, assign, verify, resume. Returns the pid."""
        if self.limits.breakaway_bits:
            raise LaunchContainmentError(
                "refusing to launch with a breakaway flag: a descendant could leave the job"
            )
        self.controller.create()
        try:
            spawned = self.launcher.spawn(command)
        except BaseException:
            self.controller.close()
            raise
        self._spawned = spawned
        self.pid = int(spawned.pid)
        try:
            self.controller.attach_process_handle(spawned.process_handle)
            self.controller.assign(self.pid)
            if not self.controller.verify_assignment(self.pid):
                raise LaunchContainmentError(
                    "the launched process is not in its job after assignment; refusing to "
                    "resume a process that containment does not hold",
                    pid=self.pid,
                )
        except BaseException as exc:
            self._abandon()
            if isinstance(exc, LaunchContainmentError):
                raise
            raise LaunchContainmentError(
                f"the launched process could not be assigned to its job: {exc}",
                pid=self.pid,
            ) from exc
        try:
            self.launcher.resume(spawned)
        except BaseException as exc:
            self._abandon()
            raise LaunchContainmentError(
                f"the launched process could not be resumed: {exc}", pid=self.pid
            ) from exc
        return self.pid

    def _abandon(self) -> None:
        """Terminate the suspended process, then close the job. Nothing survives."""
        pid = self.pid
        try:
            self.controller.terminate(1)
        except Exception:
            pass
        try:
            if self._spawned is not None:
                import win32api

                win32api.TerminateProcess(self._spawned.process_handle, 1)
                win32api.CloseHandle(self._spawned.thread_handle)
        except Exception:
            pass
        self.controller.close()
        self.closed = True

    # -- reading the job ---------------------------------------------------
    def pids(self) -> list[int]:
        """The pids the OS still counts as members of this job.

        Re-parenting does not remove a process from a job, which is the whole
        point: this list is the tree, not the parent chain. pywin32 sizes the
        returned tuple by the number of assigned processes and fills only the
        listed ones, so a zero is padding and is dropped (the same caveat the
        guard records for ``active_count``).
        """
        if self.closed or self.controller._job is None:  # noqa: SLF001 - our own controller
            return []
        try:
            import win32job
        except Exception:  # pragma: no cover - Windows only
            return []
        info = win32job.QueryInformationJobObject(
            self.controller._job, win32job.JobObjectBasicProcessIdList  # noqa: SLF001
        )
        return _process_ids(info)

    def active_count(self) -> int:
        try:
            return int(self.controller.active_count())
        except Exception:
            return 0

    def poll(self) -> int | None:
        """The exit code if the launched process has exited, else None."""
        try:
            if self.controller.wait_dead(0):
                return self.controller.exit_code()
        except Exception:
            return None
        return None

    # -- ending it ---------------------------------------------------------
    def terminate(self, exit_code: int = 1) -> dict:
        """Terminate every member of the job, then close it."""
        members_before = self.pids()
        result: dict[str, Any] = {"members": members_before, "terminated": False,
                                  "limits": self.limits.as_dict()}
        try:
            self.controller.terminate(int(exit_code))
            result["terminated"] = True
        except Exception as exc:  # noqa: BLE001
            result["error"] = f"{type(exc).__name__}: {exc}"
        result["active_after"] = self.active_count()
        self.close()
        return result

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.controller.close()
        except Exception:
            pass
