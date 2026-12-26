"""The parent side of the worker pipe (T9 prerequisite).

The worker is a child process that serves one request at a time over stdin and
stdout, one JSON object per line. This class is the parent's end of that pipe: it
writes one line per request, reads one line per answer, and never blocks forever.

Two details matter for the design's promises:

* The child is spawned **suspended** and only resumed after it has been assigned
  to the job object, so no instruction can execute outside containment.
* Reading has a deadline. A pipe read on Windows cannot be given a timeout, so a
  reader thread owns the read and this side waits on a queue. The thread only
  reads: it never decides anything, and killing the child is what stops it.
"""

from __future__ import annotations

import json
import queue
import threading
from typing import Any, IO

from .errors import HostUnavailable, HostTimeout

DEFAULT_RESPONSE_TIMEOUT_S = 30.0


class WorkerProcess:
    """One worker child, and the pipe to it."""

    def __init__(self, process: Any, stdin: IO[str], stdout: IO[str], *,
                 timeout_s: float = DEFAULT_RESPONSE_TIMEOUT_S) -> None:
        if timeout_s <= 0:
            raise ValueError("the response timeout must be positive")
        self.process = process
        self.stdin = stdin
        self.stdout = stdout
        self.timeout_s = timeout_s
        self._answers: "queue.Queue[dict | None]" = queue.Queue()
        self._closed = False
        self._reader = threading.Thread(target=self._read_forever, name="host-worker-reader",
                                        daemon=True)
        self._reader.start()

    # -- construction -----------------------------------------------------

    @classmethod
    def attach(cls, process: Any, *, timeout_s: float = DEFAULT_RESPONSE_TIMEOUT_S) -> "WorkerProcess":
        """Wrap a child that already has pipes. Used by the native tests."""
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
        if "\n" in line:  # pragma: no cover - json.dumps never emits a raw newline
            raise HostUnavailable("a request must be one line")
        try:
            self.stdin.write(line + "\n")
            self.stdin.flush()
        except (BrokenPipeError, ValueError, OSError) as exc:
            raise HostUnavailable(f"the worker pipe is gone: {exc}") from exc

    def receive(self, *, timeout_s: float | None = None) -> dict:
        """The next answer, or a timeout. A closed pipe is a dead worker."""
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

        The read side is deliberately left to its thread: closing a stream that
        another thread is blocked reading waits for that read to return, which is
        exactly the hang this class exists to avoid.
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
                    self._answers.put({"ok": False, "error": "unparseable_answer", "raw": line[:200]})
        finally:
            self._answers.put(None)


def spawn_suspended(command: list[str], *, timeout_s: float = DEFAULT_RESPONSE_TIMEOUT_S,
                    launcher: Any = None) -> WorkerProcess:
    """Start the worker suspended with pipes, assign it, then resume.

    Not implemented yet, and refused rather than half-done. ``CreateProcess``
    can start a child suspended, and ``PywinautoProcessLauncher`` does exactly
    that, but the child's stdin and stdout have to be created as inheritable
    pipe handles and passed to that call. ``subprocess.Popen`` cannot stand in
    for it: it exposes no thread handle, so nothing could resume the child.

    Until this is written, the native suite starts its worker with
    ``WorkerProcess.attach`` and proves the protocol, the guard and the kill
    path against that child. What it cannot prove that way is the suspension
    ordering, which stays T5's E1 evidence until this function exists.
    """
    raise HostUnavailable(
        "the piped suspended spawn is not implemented: CreateProcess needs "
        "inheritable pipe handles, and the launcher only returns process and "
        "thread handles today"
    )
