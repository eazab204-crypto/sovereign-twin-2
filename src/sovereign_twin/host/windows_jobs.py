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

from typing import Any

from .errors import HostUnavailable

#: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE. The only limit the design sets.
KILL_ON_JOB_CLOSE = 0x00002000
#: The flags that would let a descendant escape the job. Never set.
BREAKAWAY_OK = 0x00000800
SILENT_BREAKAWAY_OK = 0x00001000

#: The flags the design does set, as a single value a test can assert on.
LIMIT_FLAGS = KILL_ON_JOB_CLOSE

#: The job handle must not be inheritable.
INHERIT_HANDLES = False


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
        return {"jobAttributes": None, "name": None, "inherit": INHERIT_HANDLES}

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
        win32job = self._require()
        # A named or inheritable job would be reachable by the child; both are
        # refused by construction rather than by convention.
        if self.creation_arguments()["inherit"]:
            raise HostUnavailable("refusing to create an inheritable job object")
        self._job = win32job.CreateJobObject(None, None)
        info = win32job.QueryInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] = LIMIT_FLAGS
        win32job.SetInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation, info)
        self.closed = False

    def attach_process_handle(self, process_handle: Any) -> None:
        """Give the controller the process handle the worker was created with."""
        self._process_handle = process_handle

    def assign(self, pid: int) -> None:
        win32job = self._require()
        if self._job is None:
            raise HostUnavailable("the job object does not exist")
        if self._process_handle is None:
            raise HostUnavailable(
                "assignment needs the process handle from CreateProcess, not a pid"
            )
        win32job.AssignProcessToJobObject(self._job, self._process_handle)

    def verify_assignment(self, pid: int) -> bool:
        win32job = self._require()
        if self._job is None or self._process_handle is None:
            return False
        return bool(win32job.IsProcessInJob(self._process_handle, self._job))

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
        import win32event

        if self._process_handle is None:
            return False
        result = win32event.WaitForSingleObject(self._process_handle, int(timeout_s * 1000))
        return result == win32event.WAIT_OBJECT_0

    def exit_code(self) -> int | None:
        """Recorded as evidence, never used as the liveness test."""
        try:
            import win32process

            return int(win32process.GetExitCodeProcess(self._process_handle))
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
