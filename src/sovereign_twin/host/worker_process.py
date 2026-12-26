"""The parent side of the worker pipe, and the suspended spawn (T9).

The worker is a child process that serves one request at a time over stdin and
stdout, one JSON object per line. This module is the parent's end of that pipe,
and it is also the only place that starts the child.

The ordering is the whole point:

1. two pipes, with only the child's ends inheritable;
2. ``CreateProcessW`` with ``CREATE_SUSPENDED``, so the child exists but runs
   nothing;
3. ``AssignProcessToJobObject`` with the process handle that call returned -
   a pid is not enough, which is what the third native run proved;
4. ``IsProcessInJob`` must say yes;
5. only then ``ResumeThread``.

A failure at any step terminates the child and closes every handle before the
exception leaves. Nothing here reports a bare ``OSError``: each failure is a
``HostUnavailable`` or a ``HostTimeout`` carrying the Win32 error.

The Win32 calls sit behind ``Win32ProcessApi`` so the ordering above can be tested
on Linux with a stub, and so the one part that can only run on Windows is a small,
readable class rather than something threaded through the protocol.
"""

from __future__ import annotations

import json
import queue
import struct
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from typing import Any, IO

from .errors import HostUnavailable, HostTimeout

DEFAULT_RESPONSE_TIMEOUT_S = 30.0

def handle_value(handle: Any) -> int:
    """A Win32 handle as a plain Python int.

    Handles arrive in three shapes: a ctypes HANDLE instance, a bare int, and -
    the shape that caused the fourth native run - the raw eight bytes of the
    handle read back out of a struct or a buffer. ``int()`` on those bytes is a
    ValueError, so the conversion is explicit here and nowhere else.
    """
    if isinstance(handle, bool):
        raise HostUnavailable("a boolean is not a handle")
    if isinstance(handle, int):
        return handle
    if isinstance(handle, (bytes, bytearray, memoryview)):
        raw = bytes(handle)
        if len(raw) < 8:
            raise HostUnavailable(f"a handle needs eight bytes, got {len(raw)}")
        return struct.unpack("<Q", raw[:8])[0]
    value = getattr(handle, "value", None)
    if isinstance(value, int):
        return value
    if isinstance(value, bytes):
        return handle_value(value)
    try:
        return int(handle)
    except (TypeError, ValueError) as exc:
        raise HostUnavailable(f"{type(handle).__name__} is not a handle: {exc}") from exc




#: Windows creation flags. No breakaway bit: the child must not be able to leave
#: the job object, which is what makes termination of the job meaningful.
CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
STARTF_USESTDHANDLES = 0x00000100
HANDLE_FLAG_INHERIT = 0x00000001


class Win32ProcessApi:
    """The Win32 calls the spawn needs, declared once.

    Every function that returns a handle gets an explicit ``restype``: ctypes
    assumes a 32-bit int otherwise, and a truncated 64-bit handle is exactly the
    bug that stopped the input observer's hooks from installing.
    """

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel32 = kernel32

        kernel32.CreatePipe.restype = wintypes.BOOL
        kernel32.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE),
                                        ctypes.POINTER(wintypes.HANDLE),
                                        ctypes.c_void_p, wintypes.DWORD]
        kernel32.SetHandleInformation.restype = wintypes.BOOL
        kernel32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                  wintypes.DWORD]
        kernel32.CreateProcessW.restype = wintypes.BOOL
        kernel32.CreateProcessW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
            ctypes.c_void_p, ctypes.c_void_p,
        ]
        kernel32.ResumeThread.restype = wintypes.DWORD
        kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    # -- pipes ------------------------------------------------------------

    def create_pipes(self) -> dict[str, Any]:
        """Two pipes. Only the child's ends are inheritable."""
        ctypes, wintypes = self.ctypes, self.wintypes

        class SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                        ("bInheritHandle", wintypes.BOOL)]

        attributes = SECURITY_ATTRIBUTES()
        attributes.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
        attributes.bInheritHandle = True

        def one_pipe() -> tuple[Any, Any]:
            read_end = wintypes.HANDLE()
            write_end = wintypes.HANDLE()
            if not self.kernel32.CreatePipe(ctypes.byref(read_end), ctypes.byref(write_end),
                                            ctypes.byref(attributes), 0):
                raise HostUnavailable(
                    f"the worker pipes could not be created (win32 error {ctypes.get_last_error()})"
                )
            return read_end, write_end

        stdin_read, stdin_write = one_pipe()
        stdout_read, stdout_write = one_pipe()
        # The parent's ends must not be inherited by anything else it starts.
        for handle in (stdin_write, stdout_read):
            if not self.kernel32.SetHandleInformation(handle_value(handle),
                                                      HANDLE_FLAG_INHERIT, 0):
                raise HostUnavailable(
                    "the parent end of a worker pipe could not be made non-inheritable "
                    f"(win32 error {ctypes.get_last_error()})"
                )
        # Every handle leaves this function as an int, so nothing downstream has
        # to guess what shape it is holding.
        return {"child_stdin": handle_value(stdin_read), "parent_stdin": handle_value(stdin_write),
                "parent_stdout": handle_value(stdout_read), "child_stdout": handle_value(stdout_write)}

    # -- the process ------------------------------------------------------

    def create_suspended(self, command: list[str], handles: dict[str, Any]) -> dict[str, Any]:
        ctypes, wintypes = self.ctypes, self.wintypes

        class STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
                ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
                ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
                ("hStdError", wintypes.HANDLE),
            ]

        class PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                        ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]

        startup = STARTUPINFOW()
        startup.cb = ctypes.sizeof(STARTUPINFOW)
        startup.dwFlags = STARTF_USESTDHANDLES
        startup.hStdInput = wintypes.HANDLE(handle_value(handles["child_stdin"]))
        startup.hStdOutput = wintypes.HANDLE(handle_value(handles["child_stdout"]))
        startup.hStdError = wintypes.HANDLE(handle_value(handles["child_stdout"]))
        information = PROCESS_INFORMATION()
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        flags = CREATE_SUSPENDED | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT
        created = self.kernel32.CreateProcessW(
            None, line, None, None, True, flags, None, None,
            ctypes.byref(startup), ctypes.byref(information),
        )
        if not created:
            raise HostUnavailable(
                "the worker process could not be created "
                f"(win32 error {ctypes.get_last_error()})"
            )
        # The process and thread handles are ints from here on: they are passed to
        # pywin32 and to ResumeThread, and neither should have to unpack bytes.
        return {"pid": int(information.dwProcessId),
                "process_handle": handle_value(information.hProcess),
                "thread_handle": handle_value(information.hThread)}

    def resume(self, thread_handle: Any) -> None:
        if self.kernel32.ResumeThread(handle_value(thread_handle)) == 0xFFFFFFFF:
            raise HostUnavailable(
                f"the worker could not be resumed (win32 error {self.ctypes.get_last_error()})"
            )

    def terminate(self, process_handle: Any, exit_code: int = 1) -> None:
        self.kernel32.TerminateProcess(handle_value(process_handle), int(exit_code))

    def close(self, handle: Any) -> None:
        try:
            self.kernel32.CloseHandle(handle_value(handle))
        except Exception:
            pass

    # -- handles into Python streams --------------------------------------

    def text_stream(self, handle: Any, *, mode: str) -> IO[str]:
        import msvcrt
        import os

        flags = os.O_RDONLY if mode == "r" else 0
        if mode == "w":
            flags = os.O_WRONLY
        try:
            descriptor = msvcrt.open_osfhandle(handle_value(handle), flags)
        except OSError as exc:
            raise HostUnavailable(f"a worker pipe could not be used: {exc}") from exc
        return os.fdopen(descriptor, mode, encoding="utf-8", newline="\n", buffering=1)


# -- the child, once it exists --------------------------------------------

@dataclass
class SpawnedWorker:
    """What the spawn produced: the child's identity and its two handles."""

    pid: int
    process_handle: Any
    thread_handle: Any
    resumed: bool = False
    api: Win32ProcessApi | None = None

    def resume(self) -> None:
        if self.resumed:
            return
        api = self.api or Win32ProcessApi()
        api.resume(self.thread_handle)
        self.resumed = True

    def terminate(self, exit_code: int = 1) -> None:
        api = self.api or Win32ProcessApi()
        api.terminate(self.process_handle, exit_code)

    def close(self) -> None:
        api = self.api or Win32ProcessApi()
        for handle in (self.thread_handle, self.process_handle):
            api.close(handle)
        self.thread_handle = None
        self.process_handle = None


class WorkerProcess:
    """One worker child, and the pipe to it."""

    def __init__(self, process: Any, stdin: IO[str], stdout: IO[str], *,
                 timeout_s: float = DEFAULT_RESPONSE_TIMEOUT_S,
                 spawned: SpawnedWorker | None = None) -> None:
        if timeout_s <= 0:
            raise ValueError("the response timeout must be positive")
        self.process = process
        self.stdin = stdin
        self.stdout = stdout
        self.spawned = spawned
        self.timeout_s = timeout_s
        self._answers: "queue.Queue[dict | None]" = queue.Queue()
        self._closed = False
        self._reader = threading.Thread(target=self._read_forever, name="host-worker-reader",
                                        daemon=True)
        self._reader.start()

    @classmethod
    def attach(cls, process: Any, *, timeout_s: float = DEFAULT_RESPONSE_TIMEOUT_S) -> "WorkerProcess":
        """Wrap a child that already has pipes. Used by tests, not by the host."""
        stdin = getattr(process, "stdin", None)
        stdout = getattr(process, "stdout", None)
        if stdin is None or stdout is None:
            raise HostUnavailable("the worker was started without pipes")
        return cls(process, stdin, stdout, timeout_s=timeout_s)

    @property
    def pid(self) -> int:
        return int(self.process.pid)

    # -- the protocol -----------------------------------------------------

    def send(self, request: dict) -> None:
        if self._closed:
            raise HostUnavailable("the worker pipe is closed")
        line = json.dumps(request, sort_keys=True)
        try:
            self.stdin.write(line + "\n")
            self.stdin.flush()
        except (BrokenPipeError, ValueError, OSError) as exc:
            raise HostUnavailable(f"the worker pipe is gone: {exc}") from exc

    def receive(self, *, timeout_s: float | None = None) -> dict:
        if self._closed:
            raise HostUnavailable("the worker pipe is closed")
        deadline = self.timeout_s if timeout_s is None else timeout_s
        try:
            answer = self._answers.get(timeout=deadline)
        except queue.Empty as exc:
            raise HostTimeout(f"the worker did not answer within {deadline}s") from exc
        if answer is None:
            raise HostUnavailable("the worker closed its output without answering")
        return answer

    def request(self, request: dict, *, timeout_s: float | None = None) -> dict:
        self.send(request)
        return self.receive(timeout_s=timeout_s)

    # -- lifecycle --------------------------------------------------------

    def close(self) -> None:
        """Close the request pipe.

        The read side is left to its thread: closing a stream another thread is
        blocked reading waits for that read, which is the hang this class exists
        to avoid.
        """
        self._closed = True
        try:
            self.stdin.close()
        except Exception:
            pass

    def _read_forever(self) -> None:
        try:
            for line in self.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    self._answers.put(json.loads(line))
                except json.JSONDecodeError:
                    self._answers.put({"ok": False, "error": "unparseable_answer",
                                       "raw": line[:200]})
        finally:
            self._answers.put(None)


def spawn_suspended(command: list[str], *, jobs: Any, api: Win32ProcessApi | None = None,
                    timeout_s: float = DEFAULT_RESPONSE_TIMEOUT_S,
                    resume: bool = True) -> WorkerProcess:
    """Start the worker suspended, put it in the job, then resume it.

    ``jobs`` is a ``JobController`` that has already created its job object. The
    assignment uses the process handle from ``CreateProcessW``, because a pid is
    not a handle and the third native run said so in as many words.
    """
    if not sys.platform.startswith("win"):
        raise HostUnavailable(
            "the suspended worker spawn needs Windows: CreateProcessW, job objects "
            "and inheritable pipe handles are the mechanism, not a detail"
        )
    api = api or Win32ProcessApi()
    handles = api.create_pipes()
    created: dict[str, Any] | None = None
    try:
        created = api.create_suspended(command, handles)
        # Normalised here as well as inside the API class: whatever shape an
        # implementation hands back, nothing downstream sees bytes.
        created = {**created,
                   "process_handle": handle_value(created["process_handle"]),
                   "thread_handle": handle_value(created["thread_handle"])}
        spawned = SpawnedWorker(pid=created["pid"], process_handle=created["process_handle"],
                                thread_handle=created["thread_handle"], api=api)
        jobs.attach_process_handle(created["process_handle"])
        jobs.assign(created["pid"])
        if not jobs.verify_assignment(created["pid"]):
            raise HostUnavailable(
                "the worker is not in the job object after assignment; refusing to "
                "resume a process that containment does not hold"
            )
        if resume:
            spawned.resume()
        stdin = api.text_stream(handles["parent_stdin"], mode="w")
        stdout = api.text_stream(handles["parent_stdout"], mode="r")
        worker = WorkerProcess(spawned, stdin, stdout, timeout_s=timeout_s, spawned=spawned)
        return worker
    except BaseException:
        # Nothing may be left running or open when this fails.
        if created is not None:
            try:
                api.terminate(created["process_handle"])
            except Exception:
                pass
            for key in ("process_handle", "thread_handle"):
                api.close(created[key])
        for key in ("child_stdin", "parent_stdin", "parent_stdout", "child_stdout"):
            if handles.get(key):
                api.close(handles[key])
        raise
    finally:
        # The child's ends belong to the child now; the parent keeps only its own.
        for key in ("child_stdin", "child_stdout"):
            if handles.get(key):
                api.close(handles[key])
