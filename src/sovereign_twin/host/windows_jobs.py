"""The pywin32 job object, behind the guard's JobController seam (T5).

Every call here is one Win32 call, and the module imports pywin32 lazily so the
Linux suite can import and test the parts that are configuration rather than
syscalls: the limit flags, the inheritance of the handle, and the order of the
calls.

Two properties are load-bearing and are asserted by tests rather than trusted:

* ``LIMIT_FLAGS`` is ``KILL_ON_JOB_CLOSE`` and nothing else. No ``BREAKAWAY_OK``
  and no ``SILENT_BREAKAWAY_OK``: a descendant must not be able to leave the
  job, because the whole-tree claim rests on that.
* the job handle is created **non-inheritable**. A child holding a copy would
  keep the job alive after the parent closed its own, and the backstop would
  never fire.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Any

from .errors import HostUnavailable
from .worker_process import handle_value

#: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE. The only limit the design sets.
KILL_ON_JOB_CLOSE = 0x00002000
#: The flags that would let a descendant escape the job. Never set.
BREAKAWAY_OK = 0x00000800
SILENT_BREAKAWAY_OK = 0x00001000

#: The flags the design does set, as a single value a test can assert on.
LIMIT_FLAGS = KILL_ON_JOB_CLOSE

#: The job handle must not be inheritable.
INHERIT_HANDLES = False

#: Process rights, spelled out here rather than read from win32con so that the
#: mask is testable on a platform without pywin32.
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100
PROCESS_QUERY_INFORMATION = 0x0400
SYNCHRONIZE = 0x00100000

#: What the handle the controller opens has to be able to do: set quota and
#: terminate for the assignment, query for IsProcessInJob and the exit code, and
#: synchronize for WaitForSingleObject. Without SYNCHRONIZE the wait after a
#: successful TerminateJobObject fails with access denied, which is what made a
#: contained run report the taskkill fallback instead of the job.
PROCESS_ACCESS = (PROCESS_TERMINATE | PROCESS_SET_QUOTA
                  | PROCESS_QUERY_INFORMATION | SYNCHRONIZE)


class PywinautoJobController:
    """``JobController`` over ``win32job``.

    The handles live for the controller's lifetime. ``close()`` is called by the
    guard in exactly one place: after a verified termination.
    """

    LIMIT_FLAGS = LIMIT_FLAGS
    INHERIT_HANDLES = INHERIT_HANDLES

    def __init__(self) -> None:
        self._job: Any = None
        self._process_handle: Any = None
        self.closed = False

    # -- construction arguments, testable without Windows -----------------

    @classmethod
    def creation_arguments(cls) -> dict[str, Any]:
        """The arguments ``CreateJobObject`` is given. Read by the tests."""
        # The name is the empty string, not None: pywin32 requires a string and
        # raises TypeError('None is not a valid string in this context') before
        # any Win32 call happens. An empty name means an unnamed job, which is
        # what the security rule wants.
        return {"jobAttributes": None, "name": "", "inherit": INHERIT_HANDLES}

    @classmethod
    def limit_information(cls) -> dict[str, int]:
        return {"LimitFlags": LIMIT_FLAGS}

    @staticmethod
    def breakaway_bits() -> int:
        return LIMIT_FLAGS & (BREAKAWAY_OK | SILENT_BREAKAWAY_OK)

    # -- the seam ---------------------------------------------------------

    def _require(self) -> Any:
        try:
            import win32job
        except Exception as exc:  # pragma: no cover - Windows only
            raise HostUnavailable(
                "win32job is not importable; the job object needs Windows"
            ) from exc
        return win32job

    def create(self) -> None:
        """Create the job object, once.

        Idempotent because the guard calls it on start and the spawn calls it
        before the child exists: creating a second job would leave the worker in
        the first one and the guard looking at the second.
        """
        if self._job is not None and not self.closed:
            return
        win32job = self._require()
        # A named or inheritable job would be reachable by the child; both are
        # refused by construction rather than by convention.
        if self.creation_arguments()["inherit"]:
            raise HostUnavailable("refusing to create an inheritable job object")
        try:
            self._job = self._create_job(win32job)
        except TypeError as exc:
            # pywin32 refuses None where it wants a string, and the refusal is a
            # bare TypeError that says nothing about the job object. It happened
            # on the first native run, so it is translated rather than passed on.
            raise HostUnavailable(
                "the job object could not be created: pywin32 needs a string name "
                f"({exc})"
            ) from exc
        info = win32job.QueryInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = LIMIT_FLAGS
        win32job.SetInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation, info)
        self.closed = False

    @staticmethod
    def _create_job(win32job: Any) -> Any:
        """Create an unnamed job object.

        ``CreateJobObject`` takes an optional name, and pywin32's wrapper requires
        a *string* for it: passing ``None`` raises
        ``TypeError('None is not a valid string in this context')`` before any
        Win32 call happens. The empty string is how an unnamed job is asked for,
        and unnamed is what the security rule wants - a named job would be
        reachable by name from another process.
        """
        return win32job.CreateJobObject(None, "")

    def attach_process_handle(self, process_handle: Any) -> None:
        """Give the controller the process handle the worker was created with.

        The suspended-spawn path hands over the handle ``CreateProcess``
        returned, because it already has one and the child cannot run before it
        is assigned. A caller that only has a pid does not need this: ``assign``
        opens a handle of its own.
        """
        self._process_handle = process_handle

    def open_process_handle(self, pid: int) -> Any:
        """Open a handle on this pid, with the rights the assignment needs.

        ``AssignProcessToJobObject`` takes a handle and never a pid. The handle
        is opened by the controller so that the controller owns it: a handle
        borrowed from ``subprocess.Popen`` must not be closed here, because
        Popen still uses it.
        """
        import win32api

        return win32api.OpenProcess(PROCESS_ACCESS, False, int(pid))

    def assign(self, pid: int) -> None:
        win32job = self._require()
        if self._job is None:
            raise HostUnavailable("the job object does not exist")
        if self._process_handle is None:
            self._process_handle = self.open_process_handle(pid)
        win32job.AssignProcessToJobObject(self._job, handle_value(self._process_handle))

    def verify_assignment(self, pid: int) -> bool:
        win32job = self._require()
        if self._job is None or self._process_handle is None:
            return False
        return bool(win32job.IsProcessInJob(handle_value(self._process_handle), self._job))

    def terminate(self, exit_code: int) -> None:
        win32job = self._require()
        if self._job is None:
            raise HostUnavailable("the job object does not exist")
        win32job.TerminateJobObject(self._job, int(exit_code))

    def active_count(self) -> int:
        win32job = self._require()
        if self._job is None:
            raise HostUnavailable("the job object does not exist")
        # The accounting count, never the pid list: pywin32 sizes that tuple by
        # the number of assigned processes and fills only the listed ones, so
        # its length is not a liveness signal (A18).
        info = win32job.QueryInformationJobObject(
            self._job, win32job.JobObjectBasicAccountingInformation
        )
        return int(info["ActiveProcesses"])

    def wait_dead(self, timeout_s: float) -> bool:
        """True only when the whole job is verified gone.

        The original process handle being signalled says the process we started
        has exited. It says nothing about the processes that process started,
        which is what the containment claim is about. The job's accounting count
        is the tree, so both are required: signalled *and* ``ActiveProcesses``
        zero. A count that cannot be read is False, not True - an unreadable
        measurement is not an empty job.
        """
        import time

        import win32event

        if self._process_handle is None:
            return False
        deadline = time.monotonic() + float(timeout_s)
        signalled = False
        while True:
            if not signalled:
                result = win32event.WaitForSingleObject(handle_value(self._process_handle), 0)
                signalled = result == win32event.WAIT_OBJECT_0
            try:
                active = self.active_count()
            except Exception:
                return False
            if signalled and active == 0:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def exit_code(self) -> int | None:
        """Recorded as evidence, never used as the liveness test."""
        try:
            import win32process

            return int(win32process.GetExitCodeProcess(handle_value(self._process_handle)))
        except Exception:
            return None

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for handle in (self._process_handle, self._job):
            if handle is None:
                continue
            try:
                import win32api

                win32api.CloseHandle(handle)
            except Exception:
                pass
        self._process_handle = None
        self._job = None


#: The child is created stopped, so it can be assigned to the job before it
#: executes one instruction.
CREATE_SUSPENDED = 0x00000004
#: The flag that would let the child start outside the job. Never set.
CREATE_BREAKAWAY_FROM_JOB = 0x01000000


@dataclass(frozen=True)
class SpawnedProcess:
    """The handles a suspended spawn returns, and the pid the job needs."""

    pid: int
    process_handle: Any
    thread_handle: Any


class PywinautoProcessLauncher:
    """``CreateProcess`` with ``CREATE_SUSPENDED``, and ``ResumeThread``.

    ``subprocess.Popen`` cannot be used for this: it exposes no thread handle, so
    nothing in that API can resume a suspended child. The order the guard relies
    on is spawn, assign, verify, resume.
    """

    CREATION_FLAGS = CREATE_SUSPENDED

    @classmethod
    def creation_flags(cls) -> int:
        return cls.CREATION_FLAGS

    @classmethod
    def breakaway_bits(cls) -> int:
        return cls.CREATION_FLAGS & CREATE_BREAKAWAY_FROM_JOB

    def spawn(self, command: list[str], *, cwd: str | None = None) -> SpawnedProcess:
        try:
            import win32process
        except Exception as exc:  # pragma: no cover - Windows only
            raise HostUnavailable(
                "win32process is not importable; a suspended spawn needs Windows"
            ) from exc
        if self.breakaway_bits():
            raise HostUnavailable("refusing to spawn with a breakaway flag")
        startup = win32process.STARTUPINFO()
        process_handle, thread_handle, pid, _tid = win32process.CreateProcess(
            None, subprocess.list2cmdline(command), None, None, False,
            CREATE_SUSPENDED, None, cwd, startup,
        )
        return SpawnedProcess(pid=int(pid), process_handle=process_handle,
                              thread_handle=thread_handle)

    def resume(self, spawned: SpawnedProcess) -> None:
        """Start the child. Called only after the assignment is verified."""
        import win32process

        win32process.ResumeThread(spawned.thread_handle)
