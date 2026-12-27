"""Native verification of the session-claim protocol on the owner's machine.

One command, on Windows 10, in a checkout of this repository:

    python scripts/verify_windows_session_claims.py

It answers one question: does the protocol this repository relies on actually
behave that way on NTFS and on this Windows build? A CI runner is a different
machine and a different filesystem, and the whole point of the claim protocol is
that it depends on the operating system, not on us.

What it checks, each with the observation printed beside it:

1. hard-link publication is atomic, and a second link to the same name fails
2. an exclusive lock is exclusive across processes
3. the lock is released when its holder dies
4. a claim whose record is garbage is deferred while its writer lives
5. that same claim is recoverable once the writer is dead
6. two workers racing to recover one dead claim produce exactly one winner
7. a TTL never takes a claim from a live claimant whose identity still matches

Exit codes: 0 every check passed, 1 a check failed, 2 not Windows (nothing ran).

The output is evidence: it prints the platform, the filesystem behaviour it saw,
and a JSON summary. Nothing here touches a real browser session, and everything
happens inside a temporary directory that is removed afterwards.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from sovereign_twin.browser import sessions  # noqa: E402
from sovereign_twin.processes import identity_of  # noqa: E402

WORKER = """
import json, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from sovereign_twin.browser import sessions
from sovereign_twin.processes import identity_of
import os
manager = sessions.ClaimManager(Path(sys.argv[2]), ttl_seconds=int(sys.argv[3]))
outcome = manager.acquire(sys.argv[4], identity_of(os.getpid()))
print(json.dumps({"status": outcome.status, "claimed": outcome.claim is not None,
                  "pid": os.getpid()}), flush=True)
time.sleep(float(sys.argv[5]))
"""


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, ok: bool, **evidence) -> None:
        self.checks.append({"check": name, "ok": bool(ok), **evidence})
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
        for key, value in evidence.items():
            print(f"       {key}: {value}")

    @property
    def ok(self) -> bool:
        return all(check["ok"] for check in self.checks)


def start_worker(directory: Path, handle_id: str, *, ttl: int = 300, hold: float = 8.0):
    process = subprocess.Popen(
        [sys.executable, "-c", WORKER, str(SRC), str(directory), str(ttl), handle_id, str(hold)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    line = process.stdout.readline().strip()
    try:
        status = json.loads(line) if line else {"status": "no-output"}
    except json.JSONDecodeError:
        status = {"status": f"unparsable: {line[:120]}"}
    return process, status


def kill(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover
            process.kill()
            process.wait(timeout=10)


def check_hard_link(report: Report, directory: Path) -> None:
    target = directory / "linkcheck.claim"
    temp = directory / "linkcheck.tmp"
    temp.write_bytes(b'{"probe": true}')
    os.link(temp, target)
    first = target.read_bytes()
    conflict = None
    try:
        os.link(temp, target)
    except FileExistsError as exc:
        conflict = type(exc).__name__
    except OSError as exc:  # a filesystem without hard links
        conflict = f"{type(exc).__name__}: {exc}"
    temp.unlink(missing_ok=True)
    target.unlink(missing_ok=True)
    report.add("hard-link publication is atomic and exclusive",
               first == b'{"probe": true}' and conflict == "FileExistsError",
               content_at_publication=first.decode("utf-8", "replace"),
               second_link=conflict)


def check_exclusive_lock(report: Report, directory: Path) -> subprocess.Popen:
    process, status = start_worker(directory, "lockcheck")
    manager = sessions.ClaimManager(directory)
    competing = manager.acquire("lockcheck", identity_of(os.getpid()))
    report.add("an exclusive lock is exclusive across processes",
               status.get("status") == sessions.ACQUIRED
               and competing.status in (sessions.DEFERRED, sessions.OVERDUE),
               holder=status, competitor=competing.status,
               lock_mechanism="msvcrt.locking" if os.name == "nt" else "fcntl.flock")
    return process


def check_lock_released_on_death(report: Report, directory: Path, process: subprocess.Popen) -> None:
    kill(process)
    time.sleep(0.5)
    manager = sessions.ClaimManager(directory)
    recovered = manager.acquire("lockcheck", identity_of(os.getpid()))
    if recovered.claim is not None:
        recovered.claim.release()
    report.add("the lock is released when its holder dies",
               recovered.status == sessions.RECOVERED,
               holder_killed=process.pid, recovery=recovered.status)


def check_indeterminate(report: Report, directory: Path) -> None:
    manager = sessions.ClaimManager(directory)
    # A claim with no holder at all: the writer died between creating the name and
    # finishing the record. This is the case that must be recoverable.
    (directory / "orphan.claim").write_text('{"claimant_pid": 12')
    orphan = manager.acquire("orphan", identity_of(os.getpid()))
    if orphan.claim is not None:
        orphan.claim.release()
    report.add("a garbage claim with no holder is recovered as indeterminate",
               orphan.status == sessions.RECOVERED_INDETERMINATE,
               recovery=orphan.status)

    # A claim held by a live writer whose record is garbage. On Windows the byte
    # range lock also refuses the write, which is itself worth recording.
    process, status = start_worker(directory, "garbage")
    claim_path = directory / "garbage.claim"
    write_result = "written"
    try:
        claim_path.write_text('{"claimant_pid": 12')
    except OSError as exc:
        write_result = f"refused by the lock: {type(exc).__name__}"
    while_live = manager.acquire("garbage", identity_of(os.getpid()))
    kill(process)
    time.sleep(0.5)
    after_death = manager.acquire("garbage", identity_of(os.getpid()))
    if after_death.claim is not None:
        after_death.claim.release()
    report.add("a garbage claim is deferred while its writer lives",
               status.get("status") == sessions.ACQUIRED
               and while_live.status in (sessions.DEFERRED, sessions.OVERDUE)
               and while_live.claim is None,
               writer=status, competitor=while_live.status, garbage_write=write_result)
    report.add("a garbage claim is recoverable once its writer is dead",
               after_death.status in (sessions.RECOVERED, sessions.RECOVERED_INDETERMINATE),
               recovery=after_death.status)


def check_race(report: Report, directory: Path) -> None:
    dead = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    dead_identity = identity_of(dead.pid)
    kill(dead)
    (directory / "race.claim").write_text(json.dumps({
        "claimant_pid": dead_identity.pid,
        "claimant_create_time": dead_identity.create_time,
        "claimed_at": time.time() - 10,
        "ttl_seconds": 300,
        "token": "dead",
    }))
    workers = [start_worker(directory, "race", hold=6.0) for _ in range(2)]
    statuses = [status.get("status") for _, status in workers]
    for process, _ in workers:
        kill(process)
    report.add("two workers racing for one dead claim produce exactly one winner",
               statuses.count(sessions.RECOVERED) == 1
               and statuses.count(sessions.DEFERRED) == 1,
               statuses=statuses)


def check_ttl(report: Report, directory: Path) -> None:
    process, status = start_worker(directory, "ttlcheck", ttl=0, hold=6.0)
    manager = sessions.ClaimManager(directory, ttl_seconds=0)
    time.sleep(1.0)
    competing = manager.acquire("ttlcheck", identity_of(os.getpid()))
    kill(process)
    report.add("a TTL never takes a claim from a live claimant",
               status.get("status") == sessions.ACQUIRED
               and competing.status in (sessions.DEFERRED, sessions.OVERDUE)
               and competing.claim is None,
               holder=status, competitor=competing.status,
               note="TTL is a diagnostic, not an ownership transfer")


def main() -> int:
    print("sovereign twin: native session-claim verification")
    print(f"platform: {sys.platform}  python: {sys.version.split()[0]}")
    if sys.platform != "win32" and "--allow-non-windows" not in sys.argv:
        print("not Windows: this script verifies the Windows lock and link behaviour, "
              "so nothing ran (pass --allow-non-windows to exercise the logic elsewhere)")
        return 2
    report = Report()
    directory = Path(tempfile.mkdtemp(prefix="st-claims-"))
    try:
        check_hard_link(report, directory)
        holder = check_exclusive_lock(report, directory)
        check_lock_released_on_death(report, directory, holder)
        check_indeterminate(report, directory)
        check_race(report, directory)
        check_ttl(report, directory)
    finally:
        shutil.rmtree(directory, ignore_errors=True)
    print()
    print(json.dumps({"ok": report.ok, "checks": report.checks}, indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
