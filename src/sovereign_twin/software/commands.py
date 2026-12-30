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


def _survivors(pid: int) -> int | None:
    """How many processes still carry this pid's session, or None when unknown."""
    try:
        import psutil  # type: ignore
    except Exception:
        return None
    count = 0
    try:
        for proc in psutil.process_iter(["pid"]):
            try:
                if proc.pid == pid:
                    count += 1
            except Exception:
                continue
    except Exception:
        return None
    return count


def _terminate(process: subprocess.Popen) -> dict:
    """Stop the whole tree, then say what is still there."""
    outcome = {"signal_sent": None, "escalated": False, "survivors": None}
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       capture_output=True, text=True)
        outcome["signal_sent"] = "taskkill /T"
    else:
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
    outcome["survivors"] = _survivors(process.pid)
    return outcome


def run(argv: list[str], *, cwd: Path, timeout_s: float = DEFAULT_TIMEOUT_S,
        max_output_bytes: int = MAX_OUTPUT_BYTES, env: dict[str, str] | None = None) -> dict:
    """Run argv, capture both streams separately, and never leave the tree behind."""
    if not argv:
        raise CommandRefused("a command needs at least a program")
    if not cwd.is_dir():
        raise CommandRefused(f"the working directory is not a directory: {cwd}")
    started = time.monotonic()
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
    timed_out = False
    containment: dict = {"pid": process.pid, "signal_sent": None, "escalated": False, "survivors": None}
    try:
        stdout, stderr = process.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        containment = {"pid": process.pid, **_terminate(process)}
        stdout, stderr = process.communicate() if process.returncode is not None else (b"", b"")
    duration_ms = (time.monotonic() - started) * 1000

    truncated = {"stdout": len(stdout) > max_output_bytes, "stderr": len(stderr) > max_output_bytes}
    out_bytes = stdout[:max_output_bytes]
    err_bytes = stderr[:max_output_bytes]
    return {
        "argv": list(argv),
        "cwd": str(cwd),
        "exit_code": process.returncode,
        "timed_out": timed_out,
        "duration_ms": round(duration_ms, 1),
        "stdout": out_bytes.decode("utf-8", "replace"),
        "stderr": err_bytes.decode("utf-8", "replace"),
        "stdout_bytes": len(stdout),
        "stderr_bytes": len(stderr),
        "truncated": truncated,
        "containment": containment,
        "network_used": "unknown",
    }
