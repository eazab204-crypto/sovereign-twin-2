"""Browser sessions: states, bounds, ownership, and the cleanup claim.

The claim tests use real processes and the real filesystem. A live holder is a
real child process holding a real lock; a dead claimant is a real process that has
exited; a partially written claim is a real file that a live holder is holding
while its contents are garbage. Concurrency is two real processes, not two
threads.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sovereign_twin.browser import sessions
from sovereign_twin.processes import identity_of, is_running

SRC = str(Path(__file__).resolve().parents[1] / "src")

CLAIM_WORKER = """
import json, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from sovereign_twin.browser import sessions
from sovereign_twin.processes import identity_of
import os
manager = sessions.ClaimManager(Path(sys.argv[2]), ttl_seconds=int(sys.argv[3]))
outcome = manager.acquire(sys.argv[4], identity_of(os.getpid()))
print(json.dumps({"status": outcome.status, "claimed": outcome.claim is not None}), flush=True)
if outcome.claim is not None:
    time.sleep(float(sys.argv[5]))
"""


class FakeResource:
    def __init__(self) -> None:
        self.closed = False
        self.stopped = False

    def close(self) -> None:
        self.closed = True

    def stop(self) -> None:
        self.stopped = True


def fake_launch() -> dict:
    return {"page": FakeResource(), "context": FakeResource(),
            "browser": FakeResource(), "playwright": FakeResource()}


def sleeper() -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])


@pytest.fixture
def registry(tmp_path) -> sessions.SessionRegistry:
    registry = sessions.SessionRegistry(tmp_path / "browser_sessions")
    yield registry
    registry.close_all_best_effort()


def run_worker(directory: Path, handle_id: str, *, ttl: int = 300, hold: float = 2.0,
               wait: bool = True) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", CLAIM_WORKER, SRC, str(directory), str(ttl), handle_id, str(hold)],
        stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
    )


def worker_status(process: subprocess.Popen) -> dict:
    line = process.stdout.readline().strip()
    return json.loads(line) if line else {"status": "no-output"}


# -- handles ----------------------------------------------------------------

def test_a_handle_is_bounded_and_owned(registry):
    handle = registry.open("task-1", launch=fake_launch, max_actions=3, max_seconds=60)
    assert handle.state == sessions.OPEN
    assert handle.max_actions == 3
    assert registry.require(handle.handle_id, "task-1").handle_id == handle.handle_id


def test_a_handle_budget_is_capped_at_open(registry):
    handle = registry.open("task-1", launch=fake_launch, max_actions=9999, max_seconds=99999)
    assert handle.max_actions == sessions.CAP_MAX_ACTIONS
    assert handle.expires_at - handle.opened_at <= sessions.CAP_MAX_SECONDS + 1


def test_another_task_cannot_use_the_handle(registry):
    handle = registry.open("task-1", launch=fake_launch)
    with pytest.raises(sessions.SessionForeign):
        registry.require(handle.handle_id, "task-2")


def test_an_unknown_handle_is_a_typed_refusal(registry):
    with pytest.raises(sessions.SessionUnknown):
        registry.require("does-not-exist", "task-1")


def test_the_action_budget_expires_the_handle(registry):
    handle = registry.open("task-1", launch=fake_launch, max_actions=2)
    registry.consume(handle)
    registry.consume(handle)
    assert handle.state == sessions.EXPIRED
    with pytest.raises(sessions.SessionExpired):
        registry.require(handle.handle_id, "task-1")


def test_the_time_bound_expires_the_handle(registry):
    handle = registry.open("task-1", launch=fake_launch, max_seconds=60)
    handle.expires_at = time.time() - 1
    with pytest.raises(sessions.SessionExpired):
        registry.require(handle.handle_id, "task-1")
    assert handle.state == sessions.EXPIRED


def test_a_closed_handle_is_never_reopened(registry):
    handle = registry.open("task-1", launch=fake_launch)
    closed = registry.close(handle.handle_id, "task-1")
    assert closed["state"] == sessions.CLOSED
    assert closed["close_failures"] == []
    with pytest.raises(sessions.SessionUnusable):
        registry.require(handle.handle_id, "task-1")


def test_a_crashed_handle_is_failed_and_refused(registry):
    handle = registry.open("task-1", launch=fake_launch)
    registry.fail(handle, "TargetClosedError")
    assert handle.state == sessions.FAILED
    with pytest.raises(sessions.SessionUnusable):
        registry.require(handle.handle_id, "task-1")


def test_the_atexit_net_closes_what_is_open(registry):
    handle = registry.open("task-1", launch=fake_launch)
    resources = handle.page
    registry.close_all_best_effort()
    assert handle.state == sessions.CLOSED
    assert resources.closed is True


def test_a_close_that_raises_still_lands_in_closed(registry):
    class Broken(FakeResource):
        def close(self) -> None:
            raise RuntimeError("provider said no")

    registry.open("task-1", launch=lambda: {"page": Broken(), "context": None,
                                            "browser": None, "playwright": None})
    handle_id = next(iter(registry._handles))
    closed = registry.close(handle_id, "task-1")
    assert closed["state"] == sessions.CLOSED
    assert closed["close_failures"], "the failure has to be named, not swallowed"


# -- the claim protocol -----------------------------------------------------

def test_a_second_worker_defers_while_the_claim_is_held(tmp_path):
    manager = sessions.ClaimManager(tmp_path)
    first = manager.acquire("h1", identity_of(os.getpid()))
    assert first.status == sessions.ACQUIRED
    second = manager.acquire("h1", identity_of(os.getpid()))
    assert second.status == sessions.DEFERRED
    assert second.claim is None
    first.claim.release()


def test_a_live_claimant_keeps_the_claim_even_when_it_is_overdue(tmp_path):
    directory = tmp_path / "claims"
    directory.mkdir()
    worker = run_worker(directory, "h2", ttl=0, hold=3.0)
    assert worker_status(worker)["status"] == sessions.ACQUIRED
    manager = sessions.ClaimManager(directory, ttl_seconds=0)
    outcome = manager.acquire("h2", identity_of(os.getpid()))
    assert outcome.status in (sessions.DEFERRED, sessions.OVERDUE)
    assert outcome.claim is None, "a TTL never takes a claim from a live claimant"
    worker.kill()
    worker.wait(timeout=10)


def test_a_claimant_that_exits_can_be_recovered(tmp_path):
    directory = tmp_path / "claims"
    directory.mkdir()
    worker = run_worker(directory, "h3", hold=3.0)
    assert worker_status(worker)["status"] == sessions.ACQUIRED
    manager = sessions.ClaimManager(directory)
    assert manager.acquire("h3", identity_of(os.getpid())).status == sessions.DEFERRED
    worker.kill()
    worker.wait(timeout=10)
    time.sleep(0.2)
    recovered = manager.acquire("h3", identity_of(os.getpid()))
    assert recovered.status == sessions.RECOVERED
    assert recovered.claim is not None
    recovered.claim.release()


def test_a_partially_written_claim_is_deferred_while_its_writer_lives(tmp_path):
    directory = tmp_path / "claims"
    directory.mkdir()
    worker = run_worker(directory, "h4", hold=3.0)
    assert worker_status(worker)["status"] == sessions.ACQUIRED
    # The claimant is alive and holding the lock. A reader arriving mid-write sees
    # an incomplete record. On POSIX another handle can write into the file even
    # though the claim is locked, so the corruption is reproduced directly. On
    # Windows the byte-range lock refuses that write, which protects the record
    # more strongly, and the refusal is itself the observation.
    corrupted = True
    try:
        handle = os.open(directory / "h4.claim", os.O_RDWR)
        try:
            os.write(handle, b"garbage")
        finally:
            os.close(handle)
    except OSError:
        corrupted = False
    manager = sessions.ClaimManager(directory)
    outcome = manager.acquire("h4", identity_of(os.getpid()))
    assert outcome.status == sessions.DEFERRED
    assert outcome.claim is None, "malformed contents must never authorize a takeover"
    worker.kill()
    worker.wait(timeout=10)
    time.sleep(0.2)
    recovered = manager.acquire("h4", identity_of(os.getpid()))
    if corrupted:
        assert recovered.status == sessions.RECOVERED_INDETERMINATE
    else:
        # The record survived, so the recovery is an ordinary one. Either way the
        # claim is recoverable once the writer is dead, and never before.
        assert recovered.status in (sessions.RECOVERED, sessions.RECOVERED_INDETERMINATE)
    assert recovered.claim is not None
    recovered.claim.release()
    assert not (directory / "h4.claim").exists()


def test_two_workers_racing_to_recover_a_dead_claim_produce_one_winner(tmp_path):
    directory = tmp_path / "claims"
    directory.mkdir()
    dead = sleeper()
    dead_identity = identity_of(dead.pid)
    dead.kill()
    dead.wait(timeout=10)
    (directory / "h5.claim").write_text(json.dumps({
        "claimant_pid": dead_identity.pid,
        "claimant_create_time": dead_identity.create_time,
        "claimed_at": time.time() - 10,
        "ttl_seconds": 300,
        "token": "dead",
    }))
    workers = [run_worker(directory, "h5", hold=2.0) for _ in range(2)]
    statuses = [worker_status(worker)["status"] for worker in workers]
    for worker in workers:
        worker.kill()
        worker.wait(timeout=10)
    assert statuses.count(sessions.RECOVERED) == 1, statuses
    assert statuses.count(sessions.DEFERRED) == 1, statuses


def test_a_claim_with_no_session_record_is_removed_by_the_sweep(tmp_path):
    registry = sessions.SessionRegistry(tmp_path / "state")
    directory = registry.directory
    directory.mkdir(parents=True)
    (directory / "orphan.claim").write_text("{}")
    result = registry.sweep()
    assert any(outcome.get("outcome") == "orphan_claim_removed" for outcome in result["outcomes"])
    assert not (directory / "orphan.claim").exists()


# -- the orphan sweep -------------------------------------------------------

def write_record(directory: Path, handle_id: str, *, owner, browser=None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{handle_id}.session.json"
    path.write_text(json.dumps({
        "handle_id": handle_id,
        "task_id": "task-dead",
        "owner_pid": owner.pid,
        "owner_create_time": owner.create_time,
        "opened_at": time.time() - 60,
        "expires_at": time.time() - 1,
        "state": "OPEN",
        "browser": browser.as_dict() if browser else None,
        "driver": None,
    }))
    return path


def test_a_session_whose_owner_is_gone_is_cleaned_and_its_browser_terminated(tmp_path):
    registry = sessions.SessionRegistry(tmp_path / "state")
    browser_process = sleeper()
    try:
        browser_identity = identity_of(browser_process.pid)
        dead = sleeper()
        dead_identity = identity_of(dead.pid)
        dead.kill()
        dead.wait(timeout=10)
        path = write_record(registry.directory, "h6", owner=dead_identity, browser=browser_identity)
        result = registry.sweep()
        assert any(outcome.get("outcome") == "cleaned" for outcome in result["outcomes"])
        assert not path.exists()
        assert is_running(browser_identity) != "running"
    finally:
        if browser_process.poll() is None:
            browser_process.kill()
        browser_process.wait(timeout=10)


def test_a_session_whose_owner_is_alive_is_left_alone(tmp_path):
    registry = sessions.SessionRegistry(tmp_path / "state")
    browser_process = sleeper()
    try:
        browser_identity = identity_of(browser_process.pid)
        owner = identity_of(os.getpid())
        path = write_record(registry.directory, "h7", owner=owner, browser=browser_identity)
        result = registry.sweep()
        assert any(outcome.get("outcome") == "still_owned" for outcome in result["outcomes"])
        assert path.exists()
        assert is_running(browser_identity) == "running"
    finally:
        if browser_process.poll() is None:
            browser_process.kill()
        browser_process.wait(timeout=10)


def test_a_recorded_browser_whose_pid_was_reused_is_not_terminated(tmp_path):
    registry = sessions.SessionRegistry(tmp_path / "state")
    browser_process = sleeper()
    try:
        browser_identity = identity_of(browser_process.pid)
        forged = type(browser_identity)(pid=browser_identity.pid,
                                       create_time=browser_identity.create_time - 5.0,
                                       exe=browser_identity.exe)
        dead = sleeper()
        dead_identity = identity_of(dead.pid)
        dead.kill()
        dead.wait(timeout=10)
        write_record(registry.directory, "h8", owner=dead_identity, browser=forged)
        result = registry.sweep()
        assert any(outcome.get("outcome") == "cleaned" for outcome in result["outcomes"])
        assert browser_process.poll() is None, "a reused pid is not ours to terminate"
    finally:
        if browser_process.poll() is None:
            browser_process.kill()
        browser_process.wait(timeout=10)


def test_an_unparsable_session_record_is_left_in_place(tmp_path):
    registry = sessions.SessionRegistry(tmp_path / "state")
    registry.directory.mkdir(parents=True)
    path = registry.directory / "h9.session.json"
    path.write_text("{not json")
    result = registry.sweep()
    assert any(outcome.get("outcome") == "session_indeterminate" for outcome in result["outcomes"])
    assert path.exists()


def test_an_abandoned_temp_file_is_removed_after_the_grace_window(tmp_path):
    registry = sessions.SessionRegistry(tmp_path / "state")
    registry.directory.mkdir(parents=True)
    temp = registry.directory / "h10.claim.tmp.deadbeef"
    temp.write_text("{}")
    old = time.time() - sessions.TEMP_GRACE_SECONDS - 10
    os.utime(temp, (old, old))
    result = registry.sweep()
    assert any(outcome.get("outcome") == "temp_removed" for outcome in result["outcomes"])
    assert not temp.exists()


# -- the task-state half of the orphan sweep --------------------------------

def test_a_session_whose_task_has_ended_is_cleaned_even_though_its_owner_lives(tmp_path):
    """The case the owner-process test alone cannot see: worker alive, task over."""
    browser_process = sleeper()
    try:
        browser_identity = identity_of(browser_process.pid)
        registry = sessions.SessionRegistry(tmp_path / "state", task_active=lambda _tid: False)
        owner = identity_of(os.getpid())
        path = write_record(registry.directory, "h11", owner=owner, browser=browser_identity)
        result = registry.sweep()
        assert any(outcome.get("outcome") == "cleaned" for outcome in result["outcomes"])
        assert not path.exists()
        assert is_running(browser_identity) != "running"
    finally:
        if browser_process.poll() is None:
            browser_process.kill()
        browser_process.wait(timeout=10)


def test_a_session_whose_task_is_active_and_owner_alive_is_left_alone(tmp_path):
    browser_process = sleeper()
    try:
        browser_identity = identity_of(browser_process.pid)
        registry = sessions.SessionRegistry(tmp_path / "state", task_active=lambda _tid: True)
        owner = identity_of(os.getpid())
        path = write_record(registry.directory, "h12", owner=owner, browser=browser_identity)
        result = registry.sweep()
        assert any(outcome.get("outcome") == "still_owned" for outcome in result["outcomes"])
        assert path.exists()
        assert is_running(browser_identity) == "running"
    finally:
        if browser_process.poll() is None:
            browser_process.kill()
        browser_process.wait(timeout=10)


def test_an_unanswerable_task_store_is_not_evidence_that_the_task_ended(tmp_path):
    def broken(_task_id):
        raise RuntimeError("the store is unavailable")

    registry = sessions.SessionRegistry(tmp_path / "state", task_active=broken)
    browser_process = sleeper()
    try:
        browser_identity = identity_of(browser_process.pid)
        owner = identity_of(os.getpid())
        path = write_record(registry.directory, "h13", owner=owner, browser=browser_identity)
        result = registry.sweep()
        assert any(outcome.get("outcome") == "still_owned" for outcome in result["outcomes"])
        assert path.exists()
        assert is_running(browser_identity) == "running"
    finally:
        if browser_process.poll() is None:
            browser_process.kill()
        browser_process.wait(timeout=10)
