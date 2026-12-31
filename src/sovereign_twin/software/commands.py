"""Running one command with a deadline, containment and honest output.

The command runs as an argument vector. No shell is involved, so a semicolon in
an argument is a semicolon in an argument. The environment is an allowlist
rather than the parent's environment, so a credential the runtime holds cannot
be read by a child. The working directory is inside the workspace. On timeout
the whole process group is terminated, then swept, and the result says what was
found afterwards rather than assuming the sweep worked.

Nothing here claims isolation. ``network_used`` is reported as unknown unless a
future package can actually observe the connection table.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from pathlib import Path

from ..errors import SovereignError

#: A command longer than this is stopped. Packages set their own per call.
DEFAULT_TIMEOUT_S = 60.0

#: Captured output is capped. The rest is in the artifact, not in the answer.
MAX_OUTPUT_BYTES = 256 * 1024

#: The environment a child may see. Anything else is dropped.
ENV_ALLOW = frozenset({
    "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR",
    "LANG", "LC_ALL", "LC_CTYPE", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV",
    "PYTHONUNBUFFERED", "PYTHONIOENCODING", "COMSPEC", "PATHEXT", "APPDATA",
    "LOCALAPPDATA", "USERNAME", "USER", "NUMBER_OF_PROCESSORS",
})


class CommandRefused(SovereignError):
    """The command cannot be run as asked."""


def controlled_env(base: dict[str, str] | None = None) -> dict[str, str]:
    source = base if base is not None else os.environ
    env = {key: value for key, value in source.items() if key.upper() in ENV_ALLOW}
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


#: What a survivor sweep can conclude. Only the first is a success: the other two
#: say a process may still be running, or that nobody looked.
SURVIVORS_NONE = "verified_zero"
SURVIVORS_SOME = "survivors"
SURVIVORS_UNKNOWN = "unknown"


def _survivors(pid: int, *, pgid: int | None = None) -> dict:
    """How many processes from this run are still alive, and how we know.

    Counting the original pid answers the wrong question: a dead parent says
    nothing about the children it started, and they are the ones a timeout is
    supposed to stop. On POSIX the run is started in its own session, so every
    descendant inherits its process group and ``pgid`` is the membership test.
    A measurement that cannot be made returns ``unknown``, which is not zero.
    """
    try:
        import psutil  # type: ignore
    except Exception:
        return {"state": SURVIVORS_UNKNOWN, "count": None,
                "method": "psutil is not installed, so nothing was counted"}
    group = pgid if pgid is not None else pid
    counted = 0
    try:
        for proc in psutil.process_iter(["pid"]):
            try:
                if proc.pid == pid:
                    counted += 1
                    continue
                if os.getpgid(proc.pid) == group:
                    counted += 1
            except (ProcessLookupError, PermissionError, OSError):
                continue
            except Exception:
                continue
    except Exception as exc:
        return {"state": SURVIVORS_UNKNOWN, "count": None,
                "method": f"the process table could not be read: {exc}"}
    return {"state": SURVIVORS_NONE if counted == 0 else SURVIVORS_SOME,
            "count": counted, "method": f"process group {group}"}


def _job_for(pid: int, *, platform: str | None = None, controller_factory=None):
    """The runtime's own Job Object, when this machine can give us one.

    The Job Object is the single containment owner on Windows: the child is
    assigned to it and every process the child creates is inside it by
    inheritance, so terminating the job ends the tree. taskkill remains only as
    the fallback for a machine where the job cannot be created, and the result
    says which one was used rather than leaving it to be guessed.
    """
    platform = platform or os.name
    if platform != "nt":
        return None
    if controller_factory is None:
        try:
            from ..host.windows_jobs import PywinautoJobController as controller_factory
        except Exception:
            return None
    controller = None
    try:
        controller = controller_factory()
        controller.create()
        # The controller opens the handle the assignment needs. The handle
        # Popen holds is not passed in: Popen keeps using it, and a controller
        # that closed it would leave Popen with a dead handle.
        controller.assign(pid)
        if not controller.verify_assignment(pid):
            controller.close()
            return None
        return controller
    except Exception:
        # A job whose assignment failed must not stay open: an open job handle
        # is a live containment object, and leaving it behind would kill the
        # wrong processes when it is finally closed.
        if controller is not None:
            try:
                controller.close()
            except Exception:
                pass
        return None


def _terminate(process: subprocess.Popen, job=None, pgid: int | None = None) -> dict:
    """Stop the whole tree, then say what is still there.

    The two steps are kept apart on purpose. Terminating the job is the
    containment act, and once it has returned the tree is gone; waiting on the
    child afterwards is a measurement, and a measurement that fails must not
    send the run down the fallback path as if nothing had happened. The old
    single try block did exactly that: a wait that raised after a successful
    TerminateJobObject turned a contained run into a reported taskkill /T.
    """
    outcome = {"signal_sent": None, "escalated": False, "survivors": None,
               "survivors_state": SURVIVORS_UNKNOWN, "survivors_method": None,
               "job_object": job is not None, "job_error": None}
    if job is not None:
        try:
            job.terminate(1)
        except Exception as exc:
            outcome["job_error"] = f"terminate failed: {exc}"
            job = None
        else:
            outcome["signal_sent"] = "job object terminate"
            try:
                outcome["job_wait_dead"] = bool(job.wait_dead(5))
            except Exception as exc:
                outcome["job_error"] = f"wait after terminate failed: {exc}"
    if os.name == "nt" and job is None:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
        outcome["signal_sent"] = "taskkill /T"
    elif job is None:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            outcome["signal_sent"] = "SIGTERM to group"
        except (ProcessLookupError, PermissionError):
            outcome["signal_sent"] = "none, the process was already gone"
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            outcome["escalated"] = True
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    # The job object is the authority when there is one: it holds every process
    # the child created, so its active count is the tree, not a sample of it.
    if job is not None:
        try:
            active = job.active_count()
        except Exception as exc:
            outcome["job_error"] = f"{outcome['job_error'] or ''} active count unavailable: {exc}".strip()
        else:
            outcome["job_active_processes"] = active
            outcome["survivors"] = active
            outcome["survivors_state"] = SURVIVORS_NONE if active == 0 else SURVIVORS_SOME
            outcome["survivors_method"] = "the job object's ActiveProcesses count"
            return outcome
    sweep = _survivors(process.pid, pgid=pgid)
    outcome["survivors"] = sweep["count"]
    outcome["survivors_state"] = sweep["state"]
    outcome["survivors_method"] = sweep["method"]
    return outcome


def run(argv: list[str], *, cwd: Path, timeout_s: float = DEFAULT_TIMEOUT_S,
        max_output_bytes: int = MAX_OUTPUT_BYTES, env: dict[str, str] | None = None,
        cancel_token: threading.Event | None = None) -> dict:
    """Run argv, capture both streams separately, and never leave the tree behind."""
    if not argv:
        raise CommandRefused("a command needs at least a program")
    if not cwd.is_dir():
        raise CommandRefused(f"the working directory is not a directory: {cwd}")
    # perf_counter, not monotonic: on Windows time.monotonic() is the 15.6 ms
    # system tick, so a command that finishes inside one tick measured 0.0 ms
    # and the verification called that "no duration recorded". This clock
    # resolves a sub-microsecond interval on every platform we run on.
    started = time.perf_counter()
    creation: dict = {}
    if os.name == "nt":
        creation["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        creation["start_new_session"] = True
    process = subprocess.Popen(
        argv,
        cwd=str(cwd),
        env=env if env is not None else controlled_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **creation,
    )
    # The group is recorded while the child is certainly alive: after a timeout
    # the pid may be gone and the group is the only handle on its descendants.
    pgid = None
    if os.name != "nt":
        try:
            pgid = os.getpgid(process.pid)
        except OSError:
            pgid = None
    job = _job_for(process.pid)
    timed_out = False
    cancelled = False
    containment: dict = {"pid": process.pid, "signal_sent": None, "escalated": False,
                         "survivors": None, "job_object": job is not None}
    deadline = started + timeout_s
    while True:
        try:
            stdout, stderr = process.communicate(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            if cancel_token is not None and cancel_token.is_set():
                cancelled = True
                containment = {"pid": process.pid, **_terminate(process, job, pgid)}
                stdout, stderr = process.communicate()
                break
            if time.perf_counter() >= deadline:
                timed_out = True
                containment = {"pid": process.pid, **_terminate(process, job, pgid)}
                stdout, stderr = process.communicate()
                break
    if job is not None:
        try:
            job.close()
        except Exception:
            pass
    duration_ms = (time.perf_counter() - started) * 1000

    truncated = {"stdout": len(stdout) > max_output_bytes, "stderr": len(stderr) > max_output_bytes}
    out_bytes = stdout[:max_output_bytes]
    err_bytes = stderr[:max_output_bytes]
    return {
        "argv": list(argv),
        "cwd": str(cwd),
        "exit_code": process.returncode,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "duration_ms": round(duration_ms, 1),
        "stdout": out_bytes.decode("utf-8", "replace"),
        "stderr": err_bytes.decode("utf-8", "replace"),
        "stdout_bytes": len(stdout),
        "stderr_bytes": len(stderr),
        "truncated": truncated,
        "containment": containment,
        "network_used": "unknown",
    }
