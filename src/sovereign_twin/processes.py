"""Validated process identity, tree snapshots and tree termination.

This is the part of the capability-completion work that decides whether a pid may
be signalled. A pid is a number the operating system reuses; the identity of a
process is the number plus the creation time the OS reports for it, plus the
image it was started from. Nothing here signals a number: every signal is
preceded by a revalidation of the recorded identity, and an identity that cannot
be established means no signal.

Two shapes live here:

``snapshot_tree``
    reads the whole eligible tree once, validates every node against the root it
    was launched from, and returns the snapshot that termination then executes.
    Termination never re-discovers the tree, so a process that re-parents during
    the sweep cannot change what is being swept.

``terminate_tree``
    walks the snapshot deepest-first, the launched process last, revalidating
    each node immediately before its own signal and recording exactly what was
    observed. A natural exit, an identity change and an ancestry change are three
    different outcomes, because they mean three different things to a reviewer.

psutil is imported lazily: it is part of the host extra, and importing this
module must not make the base install depend on it.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

from .errors import SovereignError

#: The most processes one launch may account for, the root included.
MAX_TREE_NODES = 32

#: How long a single termination may wait before the one escalation to kill.
WAIT_TIMEOUT_S = 5.0

# -- outcomes --------------------------------------------------------------

#: Our process is gone: the pid is absent, or the number now belongs to another
#: process. Either way the launch is no longer running, and nothing is signalled.
EXITED_NATURALLY = "exited_naturally"
#: Same pid and same creation time, different image: not the process we launched.
IDENTITY_CHANGED = "identity_changed"
#: The image could not be read, so identity cannot be established.
IDENTITY_UNVERIFIED = "identity_unverified"
#: Same identity, but the process no longer sits where the snapshot recorded it.
ANCESTRY_CHANGED = "ancestry_changed"
#: Ancestry was revalidated live against the snapshot.
ANCESTRY_LIVE = "ancestry_live"
#: The recorded parent is gone, so the snapshot's ancestry is the record.
ANCESTRY_SNAPSHOT_ONLY = "ancestry_snapshot_only"
#: The root has no parent, so there is no ancestry to check.
ANCESTRY_NOT_APPLICABLE = "ancestry_not_applicable"
TERMINATED_GRACEFUL = "terminated_graceful"
TERMINATED_KILLED = "terminated_killed"
STILL_RUNNING = "still_running"
SKIPPED = "skipped"

#: The statuses that mean "this process is no longer ours and is not running".
SETTLED = frozenset({EXITED_NATURALLY, TERMINATED_GRACEFUL, TERMINATED_KILLED})


class ProcessError(SovereignError):
    """Base class for the deliberate process failures.

    The detail is carried on the exception so a caller can report which identity
    was compared with which, instead of only that they differed.
    """

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail


class ProcessProviderMissing(ProcessError):
    """psutil is not installed, so no process identity can be established."""


class ProcessGone(ProcessError):
    """The recorded process is not running any more."""


class ProcessIdentityError(ProcessError):
    """The recorded process is running, but it is not the process we recorded."""


class TooManyProcesses(ProcessError):
    """The eligible tree is larger than the cap, so the whole sweep is refused."""


# -- psutil, lazily --------------------------------------------------------

def _psutil():
    try:
        import psutil  # noqa: PLC0415 - deliberate lazy import
    except ImportError as exc:  # pragma: no cover - depends on the install extras
        raise ProcessProviderMissing(
            "psutil is not installed, so process identity cannot be established; "
            "install the host extra"
        ) from exc
    return psutil


@dataclass(frozen=True)
class ProcessIdentity:
    """What the OS says about one process, captured at one moment."""

    pid: int
    create_time: float
    exe: str | None = None

    def as_dict(self) -> dict:
        return {"pid": self.pid, "create_time": self.create_time, "exe": self.exe}


def identity_of(pid: int) -> ProcessIdentity:
    """Read a process identity, or raise ``ProcessGone``."""
    psutil = _psutil()
    try:
        proc = psutil.Process(int(pid))
        create_time = float(proc.create_time())
    except psutil.NoSuchProcess as exc:
        raise ProcessGone(f"no process with pid {pid}") from exc
    return ProcessIdentity(pid=int(pid), create_time=create_time, exe=_exe_of(proc))


def _exe_of(proc: Any) -> str | None:
    psutil = _psutil()
    try:
        return str(proc.exe())
    except (psutil.AccessDenied, psutil.ZombieProcess, OSError):
        return None


def _normcase(path: str | None) -> str | None:
    return None if path is None else os.path.normcase(path)


def is_running(identity: ProcessIdentity) -> str:
    """One of ``running``, ``exited_naturally`` or ``identity_changed``.

    ``exited_naturally`` covers two facts on purpose. A zombie is a process that
    has already exited and is waiting to be reaped by a parent that may itself be
    in this tree, so it is not running and must not be signalled. Pid reuse is the
    other: if the number now carries a different creation time then the process we
    recorded is gone, and the holder of the number is somebody else.
    """
    psutil = _psutil()
    try:
        proc = psutil.Process(identity.pid)
        if proc.status() == psutil.STATUS_ZOMBIE:
            return EXITED_NATURALLY
        create_time = float(proc.create_time())
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return EXITED_NATURALLY
    if create_time != identity.create_time:
        return EXITED_NATURALLY
    return "running"


def still_ours(identity: ProcessIdentity) -> str:
    """Revalidate a recorded identity in full: ``running`` or a refusal status."""
    state = is_running(identity)
    if state != "running":
        return state
    psutil = _psutil()
    proc = psutil.Process(identity.pid)
    exe_now = _exe_of(proc)
    if exe_now is None:
        return IDENTITY_UNVERIFIED
    if identity.exe is not None and _normcase(exe_now) != _normcase(identity.exe):
        return IDENTITY_CHANGED
    return "running"


# -- the snapshot ----------------------------------------------------------

@dataclass(frozen=True)
class TreeNode:
    """One process in the snapshot, with the facts that justify its place."""

    pid: int
    create_time: float
    exe: str | None
    ppid: int | None
    depth: int
    status: str
    reason: str | None = None
    is_root: bool = False

    @property
    def identity(self) -> ProcessIdentity:
        return ProcessIdentity(pid=self.pid, create_time=self.create_time, exe=self.exe)

    def as_dict(self) -> dict:
        return {
            "pid": self.pid,
            "create_time": self.create_time,
            "exe": self.exe,
            "ppid": self.ppid,
            "depth": self.depth,
            "status": self.status,
            "reason": self.reason,
            "root": self.is_root,
        }


@dataclass
class TreeSnapshot:
    """The validated tree, taken once, that termination executes."""

    root: TreeNode
    nodes: tuple[TreeNode, ...] = field(default_factory=tuple)

    def verified(self) -> list[TreeNode]:
        return [node for node in self.nodes if node.status == "verified"]

    def excluded(self) -> list[TreeNode]:
        return [node for node in self.nodes if node.status != "verified"]

    def all_nodes(self) -> list[TreeNode]:
        """Every node, with the root included even if the caller built the list without it."""
        nodes = list(self.nodes)
        if not any(node.pid == self.root.pid for node in nodes):
            nodes.insert(0, self.root)
        return nodes

    def termination_order(self) -> list[TreeNode]:
        """Verified nodes deepest-first, the launched process last."""
        verified = [node for node in self.all_nodes() if node.status == "verified"]
        return sorted(verified, key=lambda node: (-node.depth, node.pid))

    def as_dict(self) -> dict:
        return {
            "root": self.root.as_dict(),
            "nodes": [node.as_dict() for node in self.nodes],
            "verified": len(self.verified()),
            "excluded": len(self.excluded()),
        }


def snapshot_tree(identity: ProcessIdentity, *, max_nodes: int = MAX_TREE_NODES) -> TreeSnapshot:
    """Read and validate the eligible tree rooted at ``identity``.

    The root is validated first, because a tree whose root is not the recorded
    process is not a tree at all. A node that fails any check, and every node
    below it, is excluded: a descendant's claim to belong to this launch runs
    through the node that failed.
    """
    psutil = _psutil()
    root_state = still_ours(identity)
    if root_state == EXITED_NATURALLY:
        raise ProcessGone(f"process {identity.pid} is not running")
    if root_state != "running":
        raise ProcessIdentityError(
            f"process {identity.pid} is running but is not the recorded process: {root_state}",
            pid=identity.pid, status=root_state,
        )
    try:
        root_proc = psutil.Process(identity.pid)
        children = root_proc.children(recursive=True)
    except psutil.NoSuchProcess as exc:
        raise ProcessGone(f"process {identity.pid} exited while it was being read") from exc

    candidates = list(children)
    if len(candidates) + 1 > max_nodes:
        raise TooManyProcesses(
            f"the eligible tree has {len(candidates) + 1} processes, above the cap of {max_nodes}; "
            "nothing was terminated",
            count=len(candidates) + 1, cap=max_nodes,
        )

    # One read of each candidate's facts, then the parent links from that read.
    facts: dict[int, dict[str, Any]] = {}
    for proc in candidates:
        try:
            facts[proc.pid] = {
                "create_time": float(proc.create_time()),
                "ppid": int(proc.ppid()),
                "exe": _exe_of(proc),
            }
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            # It exited between the listing and the read: it is not in the tree.
            continue
    facts[identity.pid] = {
        "create_time": identity.create_time, "ppid": int(root_proc.ppid()), "exe": identity.exe,
    }

    root = TreeNode(
        pid=identity.pid, create_time=identity.create_time, exe=identity.exe,
        ppid=facts[identity.pid]["ppid"], depth=0, status="verified", is_root=True,
    )
    nodes: list[TreeNode] = [root]
    excluded_pids: set[int] = set()

    for proc in candidates:
        fact = facts.get(proc.pid)
        if fact is None:
            continue
        depth = _depth_of(proc.pid, facts, identity.pid)
        status, reason = _validate_node(proc.pid, fact, facts, identity, depth)
        if status == "verified" and _any_ancestor_excluded(proc.pid, facts, identity.pid, excluded_pids):
            status, reason = "unverifiable", "an ancestor in the snapshot failed validation"
        if status != "verified":
            excluded_pids.add(proc.pid)
        nodes.append(TreeNode(
            pid=proc.pid, create_time=fact["create_time"], exe=fact["exe"],
            ppid=fact["ppid"], depth=depth, status=status, reason=reason,
        ))
    return TreeSnapshot(root=root, nodes=tuple(nodes))


def _depth_of(pid: int, facts: dict[int, dict[str, Any]], root_pid: int) -> int:
    depth = 0
    seen: set[int] = set()
    current = pid
    while current != root_pid and current in facts and current not in seen:
        seen.add(current)
        current = facts[current]["ppid"]
        depth += 1
        if depth > MAX_TREE_NODES:
            break
    return depth


def _ancestors(pid: int, facts: dict[int, dict[str, Any]], root_pid: int) -> list[int]:
    chain: list[int] = []
    seen: set[int] = set()
    current = facts[pid]["ppid"]
    while current != root_pid and current in facts and current not in seen:
        seen.add(current)
        chain.append(current)
        current = facts[current]["ppid"]
    return chain


def _any_ancestor_excluded(pid: int, facts: dict[int, dict[str, Any]],
                           root_pid: int, excluded: set[int]) -> bool:
    return any(ancestor in excluded for ancestor in _ancestors(pid, facts, root_pid))


def _validate_node(pid: int, fact: dict[str, Any], facts: dict[int, dict[str, Any]],
                   root: ProcessIdentity, depth: int) -> tuple[str, str | None]:
    """Ancestry, ordering and identity, in that order. First failure decides."""
    ancestors = _ancestors(pid, facts, root.pid)
    chain = ancestors + [root.pid]
    if not ancestors and fact["ppid"] != root.pid:
        # The parent chain does not reach the recorded root at all: this process
        # re-parented to something outside the launch.
        return "unverifiable", f"parent chain does not reach the recorded root (ppid {fact['ppid']})"
    for node_pid in chain:
        node_fact = facts.get(node_pid)
        if node_fact is None:
            return "unverifiable", f"parent {node_pid} disappeared before it could be validated"
        if fact["create_time"] < node_fact["create_time"]:
            return "unverifiable", (
                f"creation time is older than its parent {node_pid}: the pid was reused"
            )
        fact = node_fact
    if facts[pid]["exe"] is None:
        return "unverifiable", "the image path could not be read, so identity is unverified"
    return "verified", None


# -- termination -----------------------------------------------------------

def terminate_tree(snapshot: TreeSnapshot, *, wait_s: float = WAIT_TIMEOUT_S,
                   escalate: bool = True) -> dict:
    """Terminate the snapshot deepest-first, the launched process last.

    Every node is revalidated immediately before its own signal, and the receipt
    records what was observed rather than what was attempted.
    """
    order = snapshot.termination_order()
    outcomes: list[dict] = []
    skipped: set[int] = set()
    for node in order:
        if node.pid in skipped:
            outcomes.append(_outcome(node, SKIPPED, "an ancestor changed identity before its turn"))
            continue
        outcome = _terminate_node(node, snapshot, wait_s=wait_s, escalate=escalate)
        outcomes.append(outcome)
        if outcome["status"] in {IDENTITY_CHANGED, ANCESTRY_CHANGED, IDENTITY_UNVERIFIED}:
            for descendant in snapshot.nodes:
                if descendant.pid != node.pid and descendant.depth > node.depth:
                    skipped.add(descendant.pid)

    for node in snapshot.all_nodes():
        if node.status != "verified":
            outcomes.append(_outcome(node, SKIPPED,
                                     node.reason or "excluded by snapshot validation"))

    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome["status"]] = counts.get(outcome["status"], 0) + 1
    ok = all(outcome["status"] in SETTLED for outcome in outcomes)
    return {
        "result": "ok" if ok else "partial",
        "root": snapshot.root.as_dict(),
        "order": [outcome["pid"] for outcome in outcomes],
        "outcomes": outcomes,
        "counts": counts,
        "snapshot": snapshot.as_dict(),
    }


def _outcome(node: TreeNode, status: str, reason: str | None = None, **extra: Any) -> dict:
    payload = {
        "pid": node.pid,
        "create_time": node.create_time,
        "depth": node.depth,
        "root": node.is_root,
        "status": status,
        "reason": reason,
    }
    payload.update(extra)
    return payload


def _terminate_node(node: TreeNode, snapshot: TreeSnapshot, *, wait_s: float,
                    escalate: bool) -> dict:
    psutil = _psutil()
    identity = node.identity
    try:
        proc = psutil.Process(node.pid)
        create_time = float(proc.create_time())
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return _outcome(node, EXITED_NATURALLY, "the process was gone before its signal")

    if create_time != node.create_time:
        return _outcome(node, EXITED_NATURALLY, "the pid now belongs to another process",
                        pid_reused=True)

    exe_now = _exe_of(proc)
    if exe_now is None:
        return _outcome(node, IDENTITY_UNVERIFIED, "the image path could not be read")
    if node.exe is None:
        # The snapshot could not read the image, so identity is not established.
        return _outcome(node, IDENTITY_UNVERIFIED,
                        "no recorded image path to compare against")
    if _normcase(exe_now) != _normcase(node.exe):
        return _outcome(node, IDENTITY_CHANGED,
                        f"the image changed: {node.exe!r} is now {exe_now!r}")

    ancestry, ancestry_reason = _revalidate_ancestry(node, snapshot)
    if ancestry == ANCESTRY_CHANGED:
        return _outcome(node, ANCESTRY_CHANGED, ancestry_reason)

    try:
        proc.terminate()
        escalated = not _wait_settled(proc, identity, wait_s)
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return _outcome(node, EXITED_NATURALLY, "the process exited as it was signalled",
                        ancestry=ancestry)
    if escalated:
        if not escalate:
            return _outcome(node, STILL_RUNNING, "the process ignored terminate",
                            ancestry=ancestry)
        try:
            proc.kill()
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            pass
        _wait_settled(proc, identity, wait_s)

    # The signal returning is not proof: re-read the identity.
    state = is_running(identity)
    if state == "running":
        return _outcome(node, STILL_RUNNING, "the process is still running after the signal",
                        ancestry=ancestry, escalated=escalated)
    status = TERMINATED_KILLED if escalated else TERMINATED_GRACEFUL
    return _outcome(node, status, None, ancestry=ancestry,
                    pid_reused=(state == EXITED_NATURALLY and _pid_reused(identity)))


def _wait_settled(proc: Any, identity: ProcessIdentity, timeout_s: float) -> bool:
    """Wait until the identity is no longer running, reaping it when it is ours.

    ``psutil.Process.wait`` polls ``pid_exists``, which stays true for a zombie
    whose parent is still alive; a descendant-first sweep hits exactly that case.
    The check here is the identity's own liveness, so a zombie counts as settled
    and the sweep does not spend the whole timeout on a process that is already
    dead.
    """
    psutil = _psutil()
    deadline = time.monotonic() + max(0.0, timeout_s)
    while True:
        if is_running(identity) != "running":
            try:
                proc.wait(timeout=0.2)  # reap when the process is our own child
            except (psutil.TimeoutExpired, psutil.NoSuchProcess, psutil.ZombieProcess):
                pass
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def _pid_reused(identity: ProcessIdentity) -> bool:
    psutil = _psutil()
    try:
        return float(psutil.Process(identity.pid).create_time()) != identity.create_time
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return False


def _revalidate_ancestry(node: TreeNode, snapshot: TreeSnapshot) -> tuple[str, str | None]:
    if node.is_root:
        return ANCESTRY_NOT_APPLICABLE, None
    psutil = _psutil()
    try:
        ppid_now = int(psutil.Process(node.pid).ppid())
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return ANCESTRY_CHANGED, "the process disappeared during ancestry revalidation"
    if node.ppid is not None and ppid_now != node.ppid:
        return ANCESTRY_CHANGED, f"the parent changed from {node.ppid} to {ppid_now}"
    parent = next((candidate for candidate in snapshot.nodes if candidate.pid == node.ppid), None)
    if parent is None:
        return ANCESTRY_SNAPSHOT_ONLY, "the recorded parent is not in the snapshot"
    try:
        parent_ct = float(psutil.Process(parent.pid).create_time())
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        # Descendant-first order means a parent is only signalled after its
        # children, so a parent that is gone now exited on its own.
        return ANCESTRY_SNAPSHOT_ONLY, "the recorded parent has exited naturally"
    if parent_ct != parent.create_time:
        return ANCESTRY_CHANGED, f"the recorded parent pid {parent.pid} was reused"
    return ANCESTRY_LIVE, None


def terminate_verified(identity: ProcessIdentity, *, wait_s: float = WAIT_TIMEOUT_S) -> dict:
    """Terminate one recorded process, after revalidating it. Never on a mismatch."""
    psutil = _psutil()
    state = still_ours(identity)
    if state == EXITED_NATURALLY:
        return {"pid": identity.pid, "status": EXITED_NATURALLY, "signalled": False}
    if state != "running":
        return {"pid": identity.pid, "status": state, "signalled": False}
    try:
        proc = psutil.Process(identity.pid)
        proc.terminate()
        if not _wait_settled(proc, identity, wait_s):
            proc.kill()
            _wait_settled(proc, identity, wait_s)
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return {"pid": identity.pid, "status": EXITED_NATURALLY, "signalled": False}
    after = is_running(identity)
    return {
        "pid": identity.pid,
        "status": TERMINATED_GRACEFUL if after != "running" else STILL_RUNNING,
        "signalled": True,
    }
