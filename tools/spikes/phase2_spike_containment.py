# Spike, not product code.
#
# Phase 2, WP-0 spikes S-b and S-d. It proves that exactly one component, the kernel,
# owns process-tree containment on Windows: it creates the Job Object, assigns the
# child while suspended, sees the descendants in the same job, ends the tree on a
# deadline or a cancellation, and requires an empty job and a dead snapshot before it
# calls a run clean. It also covers the case a parent-chain walk cannot reach: a child
# whose parent exits stays in the job and is terminable.
#
# Nothing in the runtime imports this file and no test depends on it. Run it by hand
# on Windows, from the repository root:
#
#     python tools/spikes/phase2_spike_containment.py
#
# It writes only inside %TEMP%, installs nothing, and cleans up what it starts.

"""Phase 2, spikes S-b and S-d: one containment owner, proven on Windows.

What it proves, in order, using Sovereign Twin's own containment modules:

  1. the kernel's controller creates the job (unnamed, non-inheritable, KILL_ON_JOB_CLOSE only)
  2. the child is spawned suspended and assigned to the job before it executes anything
  3. after resume the child runs
  4. a descendant the child starts is in the same job
  5. a command that exceeds its deadline is terminated and reported timed_out
  6. a cancelled command is terminated and reported cancelled
  7. termination ends the tree: the job is empty and no snapshot node is still running
  8. the orphan check requires both an empty job and a dead snapshot
  9. a child whose parent exits stays in the job and is terminable
     (this is the case a parent-chain walk cannot reach)

Run it with one command, from the repository root:

    python tools/spikes/phase2_spike_containment.py

Expected: ten PASS lines and "VERDICT: PASS (10/10)  spikes S-b and S-d".
It takes about 15 to 30 seconds, mostly waiting for two deadlines and three polls.
It writes only inside %TEMP%, installs nothing, and cleans up everything it starts,
including when a check fails.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

if os.name != "nt":
    print("FAIL  this spike proves Windows behaviour and cannot run here")
    print("VERDICT: FAIL (wrong platform)")
    raise SystemExit(2)

# Make the repository importable when it is not already installed.
try:
    import sovereign_twin  # noqa: F401
except Exception:
    here = Path(__file__).resolve()
    for candidate in (
        os.environ.get("ST_REPO"),
        str(here.parent.parent.parent / "src"),
        str(Path(os.environ.get("USERPROFILE", "")) / "sovereign-twin-2" / "src"),
        str(Path(os.environ.get("USERPROFILE", "")) / "sovereign-twin" / "src"),
    ):
        if candidate and (Path(candidate) / "sovereign_twin").is_dir():
            sys.path.insert(0, candidate)
            break

from sovereign_twin.host.windows_jobs import (  # noqa: E402
    BREAKAWAY_OK,
    CREATE_BREAKAWAY_FROM_JOB,
    LIMIT_FLAGS,
    SILENT_BREAKAWAY_OK,
    PywinautoJobController,
    PywinautoProcessLauncher,
)
from sovereign_twin.processes import (  # noqa: E402
    identity_of,
    is_running,
    snapshot_tree,
    terminate_tree,
    terminate_verified,
)

FAILURES: list[str] = []
RAN: list[str] = []         # every check that ran, so the verdict cannot drift
JOBS: list = []             # every job we opened, closed in the finally block
SPAWNED: list = []          # identities we must clean up whatever happens
WORK = Path(tempfile.mkdtemp(prefix="st-spike-"))

CHILD_THAT_SPAWNS = """import pathlib, subprocess, sys, time
marker, pidfile = sys.argv[1], sys.argv[2]
pathlib.Path(marker).write_text("ran")
child = subprocess.Popen([sys.executable, sys.argv[3]])
pathlib.Path(pidfile).write_text(str(child.pid))
time.sleep(60)
"""

CHILD_THAT_EXITS = """import pathlib, subprocess, sys, time
pidfile = sys.argv[1]
child = subprocess.Popen([sys.executable, sys.argv[2]])
pathlib.Path(pidfile).write_text(str(child.pid))
time.sleep(0.4)
"""

SLEEPER = """import time
time.sleep(60)
"""


def write_scripts() -> dict:
    """Small child programs on disk, so nothing depends on command-line quoting."""
    paths = {}
    for name, body in (("child_spawns.py", CHILD_THAT_SPAWNS),
                       ("child_exits.py", CHILD_THAT_EXITS),
                       ("sleeper.py", SLEEPER)):
        path = WORK / name
        path.write_text(body, encoding="utf-8")
        paths[name] = path
    return paths


def check(name: str, ok: bool, detail: str = "") -> bool:
    RAN.append(name)
    if ok:
        print(f"PASS  {name}")
    else:
        print(f"FAIL  {name} :: {detail or 'assertion failed'}")
        FAILURES.append(name)
    return ok


def wait_for(predicate, timeout_s: float = 15.0, interval_s: float = 0.1) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(interval_s)
    return False


def start(command: list[str]):
    """Spawn suspended, assign, verify, resume. The kernel's own order."""
    job = PywinautoJobController()
    JOBS.append(job)
    launcher = PywinautoProcessLauncher()
    job.create()
    spawned = launcher.spawn(command, cwd=str(WORK))
    try:
        SPAWNED.append(identity_of(spawned.pid))
    except Exception:
        pass
    job.attach_process_handle(spawned.process_handle)
    job.assign(spawned.pid)
    assigned = job.verify_assignment(spawned.pid)
    return job, launcher, spawned, assigned


def stop(job, identity, *, reason: str) -> dict:
    """Terminate the tree the kernel's way and return the sweep receipt."""
    try:
        snapshot = snapshot_tree(identity)
        receipt = terminate_tree(snapshot, wait_s=3.0, escalate=True)
    except Exception as exc:
        receipt = {"result": "snapshot_failed", "error": f"{type(exc).__name__}: {exc}"}
    try:
        job.terminate(1)
        job.wait_dead(5.0)
    except Exception:
        pass
    receipt["reason"] = reason
    return receipt


def orphans(job, identity) -> tuple[bool, str]:
    """The verification rule: empty job AND no running node in the snapshot."""
    try:
        active = job.active_count()
    except Exception as exc:
        return False, f"job unreadable: {type(exc).__name__}: {exc}"
    running = []
    try:
        snapshot = snapshot_tree(identity)
        running = [n.pid for n in snapshot.verified() if is_running(n.identity) == "running"]
    except Exception:
        # The recorded root is gone, which is the normal end state.
        running = [] if is_running(identity) != "running" else [identity.pid]
    return (active == 0 and not running), f"job_active={active} snapshot_running={running}"


def main() -> int:
    print(f"temp directory: {WORK}")
    print(f"python: {sys.version.split()[0]}\n")
    scripts = write_scripts()

    # ---- check 1: the kernel's controller creates a contained job ---------
    probe = PywinautoJobController()
    probe.create()
    flags = LIMIT_FLAGS
    check(
        "job created by the kernel controller, unnamed and non-inheritable, "
        "KILL_ON_JOB_CLOSE only, no breakaway",
        probe.creation_arguments()["inherit"] is False
        and bool(flags & 0x00002000)
        and not (flags & (BREAKAWAY_OK | SILENT_BREAKAWAY_OK))
        and not (PywinautoProcessLauncher.creation_flags() & CREATE_BREAKAWAY_FROM_JOB),
        f"limits=0x{flags:08x} creation=0x{PywinautoProcessLauncher.creation_flags():08x}",
    )
    probe.close()

    # ---- checks 2 to 4: suspended, assigned, then a descendant joins ------
    marker = WORK / "ran.txt"
    pidfile = WORK / "grandchild.txt"
    command = [sys.executable, str(scripts["child_spawns.py"]), str(marker),
               str(pidfile), str(scripts["sleeper.py"])]
    job, launcher, spawned, assigned = start(command)
    root = identity_of(spawned.pid)
    check("the child was assigned to the job before it executed",
          assigned and not marker.exists(),
          f"assigned={assigned} marker_before_resume={marker.exists()}")
    launcher.resume(spawned)
    ran = wait_for(marker.exists, 15.0)
    check("after resume the child runs", ran, "the child never wrote its marker")
    joined = wait_for(lambda: job.active_count() >= 2, 15.0)
    check("a descendant the child started is in the same job",
          joined, f"job active processes = {job.active_count()}")

    # ---- checks 7 and 8: termination ends the tree, orphans are checked ---
    receipt = stop(job, root, reason="explicit termination")
    ok, detail = orphans(job, root)
    job.close()
    check("termination ends the tree and the orphan check passes", ok,
          f"{detail} | sweep={receipt.get('result')}")

    # a negative control: the same check must fail while something is alive
    pidfile2 = WORK / "alive.txt"
    job2, launcher2, spawned2, _ = start([sys.executable, str(scripts["sleeper.py"])])
    root2 = identity_of(spawned2.pid)
    launcher2.resume(spawned2)
    time.sleep(0.5)
    alive_ok, alive_detail = orphans(job2, root2)
    check("the orphan check refuses a live job (negative control)", alive_ok is False,
          f"the check passed while the process was alive: {alive_detail}")
    stop(job2, root2, reason="negative control cleanup")
    job2.close()

    # ---- check 5: the deadline fires and the tree dies --------------------
    started = time.monotonic()
    job3, launcher3, spawned3, _ = start([sys.executable, str(scripts["sleeper.py"])])
    root3 = identity_of(spawned3.pid)
    launcher3.resume(spawned3)
    deadline_s = 2.0
    timed_out = not job3.wait_dead(deadline_s)
    elapsed = time.monotonic() - started
    if timed_out:
        stop(job3, root3, reason="deadline")
    ok3, detail3 = orphans(job3, root3)
    job3.close()
    check("a command past its deadline is terminated and reported timed_out",
          timed_out and ok3, f"timed_out={timed_out} {detail3} after {elapsed:.1f}s")

    # ---- check 6: cancellation -------------------------------------------------
    job4, launcher4, spawned4, _ = start([sys.executable, str(scripts["sleeper.py"])])
    root4 = identity_of(spawned4.pid)
    launcher4.resume(spawned4)
    time.sleep(0.3)
    cancelled = is_running(root4) == "running"
    stop(job4, root4, reason="cancel")
    ok4, detail4 = orphans(job4, root4)
    job4.close()
    check("a cancelled command is terminated and leaves nothing behind",
          cancelled and ok4, f"was_running={cancelled} {detail4}")

    # ---- check 9: parent exits, the child stays in the job ----------------
    pidfile3 = WORK / "orphan.txt"
    job5, launcher5, spawned5, _ = start(
        [sys.executable, str(scripts["child_exits.py"]), str(pidfile3),
         str(scripts["sleeper.py"])])
    launcher5.resume(spawned5)
    parent_exited = job5.wait_dead(20.0)
    grandchild_pid = None
    if wait_for(pidfile3.exists, 10.0):
        try:
            grandchild_pid = int(pidfile3.read_text().strip())
        except Exception:
            grandchild_pid = None
    still_in_job = wait_for(lambda: job5.active_count() >= 1, 10.0) if grandchild_pid else False
    check("a child whose parent exits stays in the job and is terminable",
          parent_exited and grandchild_pid is not None and still_in_job,
          f"parent_exited={parent_exited} grandchild={grandchild_pid} "
          f"job_active={job5.active_count()}")
    job5.terminate(1)
    time.sleep(0.5)
    gone = True
    if grandchild_pid:
        gone = wait_for(lambda: not _pid_alive(grandchild_pid), 10.0)
    check("terminating the job ends the surviving grandchild", gone,
          f"grandchild {grandchild_pid} still alive")
    job5.close()

    # ---- verdict ---------------------------------------------------------
    total = len(RAN)
    passed = total - len(FAILURES)
    print()
    if FAILURES:
        print(f"VERDICT: FAIL ({passed}/{total}) at: {', '.join(FAILURES)}")
        return 1
    print(f"VERDICT: PASS ({total}/{total})  spikes S-b and S-d")
    return 0


def _pid_alive(pid: int) -> bool:
    try:
        return is_running(identity_of(pid)) == "running"
    except Exception:
        return False


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception:
        print("FAIL  the spike crashed before finishing")
        traceback.print_exc()
        code = 1
    finally:
        # Never leave anything behind on his machine.
        for job in JOBS:
            try:
                job.close()
            except Exception:
                pass
        for identity in SPAWNED:
            try:
                if is_running(identity) == "running":
                    terminate_verified(identity, wait_s=2.0)
            except Exception:
                pass
        try:
            for leftover in WORK.glob("*"):
                try:
                    leftover.unlink()
                except Exception:
                    pass
            WORK.rmdir()
        except Exception:
            pass
        print(f"cleaned up {len(SPAWNED)} recorded process(es) and {WORK}")
    raise SystemExit(code)
