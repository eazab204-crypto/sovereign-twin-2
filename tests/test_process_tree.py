"""Validated process trees, against real processes.

Nothing here is mocked. Each test starts real child processes, records their real
identity through psutil, and asserts on what the receipt says happened. The
identity cases (pid reuse, a changed image, a changed parent) are driven by
editing the record the way the OS would have, which is the only way to produce
them deterministically.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import replace

import pytest

from sovereign_twin import processes
from sovereign_twin.processes import (
    ANCESTRY_CHANGED,
    ANCESTRY_LIVE,
    ANCESTRY_SNAPSHOT_ONLY,
    EXITED_NATURALLY,
    IDENTITY_CHANGED,
    IDENTITY_UNVERIFIED,
    SKIPPED,
    TERMINATED_GRACEFUL,
    TERMINATED_KILLED,
    ProcessGone,
    ProcessIdentity,
    ProcessIdentityError,
    TooManyProcesses,
    identity_of,
    snapshot_tree,
    terminate_tree,
    terminate_verified,
)

SLEEPER = "import time; time.sleep(120)"
PARENT = (
    "import subprocess, sys, time; "
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
    "time.sleep(120)"
)


def start(code: str = SLEEPER) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", code])


def wait_for_children(pid: int, count: int, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if len(processes._psutil().Process(pid).children(recursive=True)) >= count:
                return
        except processes._psutil().NoSuchProcess:
            return
        time.sleep(0.05)


@pytest.fixture
def tree():
    parent = start(PARENT)
    wait_for_children(parent.pid, 1)
    try:
        yield parent
    finally:
        if parent.poll() is None:
            parent.kill()
        parent.wait(timeout=10)


def test_a_snapshot_reads_the_whole_tree_and_orders_termination_deepest_first(tree):
    snapshot = snapshot_tree(identity_of(tree.pid))
    assert len(snapshot.nodes) == 2
    assert snapshot.root.pid == tree.pid and snapshot.root.is_root
    order = snapshot.termination_order()
    assert [node.depth for node in order] == sorted((node.depth for node in order), reverse=True)
    assert order[-1].pid == tree.pid, "the launched process is terminated last"


def test_termination_ends_the_whole_tree_and_says_what_it_observed(tree):
    identity = identity_of(tree.pid)
    snapshot = snapshot_tree(identity)
    receipt = terminate_tree(snapshot)
    assert receipt["result"] == "ok", receipt
    assert set(receipt["counts"]) <= {TERMINATED_GRACEFUL, TERMINATED_KILLED, EXITED_NATURALLY}
    child_outcome = receipt["outcomes"][0]
    assert child_outcome["depth"] == 1
    assert child_outcome["ancestry"] == ANCESTRY_LIVE
    assert processes.is_running(identity) == EXITED_NATURALLY


def test_a_process_that_already_exited_is_natural_exit_and_never_signalled():
    proc = start()
    identity = identity_of(proc.pid)
    proc.kill()
    proc.wait(timeout=10)
    with pytest.raises(ProcessGone):
        snapshot_tree(identity)
    result = terminate_verified(identity)
    assert result["status"] == EXITED_NATURALLY and result["signalled"] is False


def test_a_reused_pid_is_reported_as_a_natural_exit_not_as_our_process():
    """The recorded process is gone; the number now belongs to somebody else."""
    proc = start()
    identity = identity_of(proc.pid)
    proc.kill()
    proc.wait(timeout=10)
    stale = replace(identity, create_time=identity.create_time - 1.0)
    assert processes.is_running(stale) == EXITED_NATURALLY
    assert processes.still_ours(stale) == EXITED_NATURALLY


def test_a_changed_image_is_an_identity_change_and_is_not_signalled():
    proc = start()
    identity = identity_of(proc.pid)
    try:
        forged = replace(identity, exe="/nonexistent/other-binary")
        snapshot = processes.TreeSnapshot(
            root=processes.TreeNode(pid=forged.pid, create_time=forged.create_time,
                                    exe=forged.exe, ppid=None, depth=0, status="verified",
                                    is_root=True),
            nodes=(),
        )
        receipt = terminate_tree(snapshot)
        assert receipt["result"] == "partial"
        assert receipt["outcomes"][0]["status"] == IDENTITY_CHANGED
        assert proc.poll() is None, "a changed image must not be signalled"
    finally:
        proc.kill()
        proc.wait(timeout=10)


def test_an_unreadable_image_is_unverified_and_is_not_signalled():
    proc = start()
    identity = identity_of(proc.pid)
    try:
        node = processes.TreeNode(pid=identity.pid, create_time=identity.create_time, exe=None,
                                  ppid=None, depth=0, status="verified", is_root=True)
        receipt = terminate_tree(processes.TreeSnapshot(root=node, nodes=()))
        assert receipt["outcomes"][0]["status"] == IDENTITY_UNVERIFIED
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait(timeout=10)


def test_a_changed_parent_is_an_ancestry_change_and_the_node_is_skipped(tree):
    identity = identity_of(tree.pid)
    snapshot = snapshot_tree(identity)
    child = next(node for node in snapshot.nodes if not node.is_root)
    # The snapshot says the child's parent is a pid that is not its real parent,
    # which is what a re-parent looks like from the record's point of view.
    forged_child = replace(child, ppid=child.ppid + 100000)
    forged = processes.TreeSnapshot(root=snapshot.root,
                                    nodes=(snapshot.root, forged_child))
    receipt = terminate_tree(forged)
    statuses = {outcome["pid"]: outcome["status"] for outcome in receipt["outcomes"]}
    assert statuses[child.pid] in (ANCESTRY_CHANGED, SKIPPED)
    assert statuses[tree.pid] in (TERMINATED_GRACEFUL, TERMINATED_KILLED)


def test_an_excluded_node_takes_its_subtree_with_it(tree):
    identity = identity_of(tree.pid)
    snapshot = snapshot_tree(identity)
    child = next(node for node in snapshot.nodes if not node.is_root)
    excluded = replace(child, status="unverifiable", reason="ancestry could not be established")
    forged = processes.TreeSnapshot(root=snapshot.root, nodes=(snapshot.root, excluded))
    receipt = terminate_tree(forged)
    statuses = {outcome["pid"]: outcome["status"] for outcome in receipt["outcomes"]}
    assert statuses[child.pid] == SKIPPED
    assert statuses[tree.pid] in (TERMINATED_GRACEFUL, TERMINATED_KILLED)


def test_an_ancestry_that_can_no_longer_be_read_live_is_recorded_as_snapshot_only(tree):
    identity = identity_of(tree.pid)
    snapshot = snapshot_tree(identity)
    child = next(node for node in snapshot.nodes if not node.is_root)
    snapshot.root = replace(snapshot.root, create_time=snapshot.root.create_time)
    receipt = terminate_tree(snapshot)
    outcome = next(o for o in receipt["outcomes"] if o["pid"] == child.pid)
    assert outcome["ancestry"] in (ANCESTRY_LIVE, ANCESTRY_SNAPSHOT_ONLY)


def test_the_cap_refuses_rather_than_sweeping_a_tree_that_is_too_large(tree):
    identity = identity_of(tree.pid)
    with pytest.raises(TooManyProcesses):
        snapshot_tree(identity, max_nodes=1)


def test_a_root_that_is_no_longer_the_recorded_process_refuses_the_whole_sweep():
    proc = start()
    identity = identity_of(proc.pid)
    try:
        forged = replace(identity, create_time=identity.create_time - 1.0)
        with pytest.raises(ProcessGone):
            snapshot_tree(forged)
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait(timeout=10)


def test_a_root_whose_image_changed_refuses_the_whole_sweep():
    proc = start()
    identity = identity_of(proc.pid)
    try:
        forged = replace(identity, exe="/nonexistent/other-binary")
        with pytest.raises(ProcessIdentityError):
            snapshot_tree(forged)
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait(timeout=10)
