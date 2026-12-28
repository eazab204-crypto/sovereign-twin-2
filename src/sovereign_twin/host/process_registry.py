"""Managed process records for launched applications (Section 1).

The host launches an executable and gets back a window whose payload carries a
pid. A pid is not an identity: the number is reused the moment the process exits,
and a tool that accepted a pid would let a later call signal whatever inherited
the number. So a launch records what the OS says about the process at spawn
time, hands out an opaque reference derived from that record, and refuses to act
on anything else. The tool schema has no pid field and there is no
terminate-by-name path anywhere in the surface.

The validation and the sweep itself live in ``sovereign_twin.processes``; this
module is the task-bound registry and the two operations the tool exposes.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from typing import Any

from ..errors import PolicyDenied
from ..processes import (
    MAX_TREE_NODES,
    ProcessGone,
    ProcessIdentity,
    ProcessIdentityError,
    identity_of,
    is_running,
    snapshot_tree,
    still_ours,
    terminate_tree,
)

PROCESS = "host.windows_process"
PROCESS_HEX_LENGTH = 16
PROCESS_REF_PATTERN = rf"^p[0-9a-f]{{{PROCESS_HEX_LENGTH}}}$"


def make_process_ref(*, pid: int, create_time: float, exe: str | None,
                     task_id: str, nonce: str) -> str:
    material = f"{pid}|{create_time}|{exe}|{task_id}|{nonce}"
    return "p" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:PROCESS_HEX_LENGTH]


@dataclass(frozen=True)
class ManagedProcess:
    """One process this host started, bound to the task that started it."""

    ref: str
    task_id: str
    identity: ProcessIdentity
    executable: str
    window_handle: int | None
    nonce: str
    job: Any = None

    def as_dict(self) -> dict:
        return {
            "process_ref": self.ref,
            "executable": self.executable,
            "window_handle": self.window_handle,
            "pid": self.identity.pid,
            "create_time": self.identity.create_time,
            "exe": self.identity.exe,
        }


class ProcessRegistry:
    """The records of this host session, keyed by reference."""

    def __init__(self, *, max_nodes: int = MAX_TREE_NODES) -> None:
        self.max_nodes = max_nodes
        self._records: dict[str, ManagedProcess] = {}

    # -- recording ---------------------------------------------------------
    def record_launch(self, *, pid: int, task_id: str, executable: str,
                      window_handle: int | None = None, job: Any = None) -> ManagedProcess:
        """Capture the identity of a process this host just started."""
        identity = identity_of(pid)
        nonce = secrets.token_hex(8)
        ref = make_process_ref(pid=identity.pid, create_time=identity.create_time,
                               exe=identity.exe, task_id=task_id, nonce=nonce)
        record = ManagedProcess(
            ref=ref, task_id=task_id, identity=identity, executable=executable,
            window_handle=window_handle, nonce=nonce, job=job,
        )
        self._records[ref] = record
        return record

    def resolve(self, ref: str, task_id: str) -> ManagedProcess:
        """The record a reference names, for the task that owns it, or a refusal."""
        record = self._records.get(str(ref))
        if record is None:
            raise PolicyDenied(
                "no process record matches this reference: it was never launched by this "
                "host, or the host session restarted",
                detail={"process_ref": ref},
            )
        if record.task_id != task_id:
            raise PolicyDenied(
                "this process was launched by another task; a reference is not transferable",
                detail={"process_ref": ref},
            )
        return record

    # -- operations --------------------------------------------------------
    def inspect(self, ref: str, task_id: str) -> dict:
        record = self.resolve(ref, task_id)
        state = is_running(record.identity)
        detail: dict[str, Any] = {
            "process": record.as_dict(),
            "state": state,
            "executable_recorded": record.executable,
        }
        if state == "running":
            detail["identity"] = still_ours(record.identity)
            detail["pid_reused"] = False
        if record.job is not None:
            try:
                detail["job"] = {"members": record.job.pids(),
                                 "active": record.job.active_count(),
                                 "limits": record.job.limits.as_dict()}
            except Exception as exc:  # noqa: BLE001
                detail["job"] = {"error": f"{type(exc).__name__}: {exc}"}
        else:
            detail["pid_reused"] = True
            detail["identity"] = state
        return detail

    def terminate(self, ref: str, task_id: str) -> dict:
        """Snapshot the whole eligible tree, then terminate it deepest-first."""
        record = self.resolve(ref, task_id)
        try:
            snapshot = snapshot_tree(record.identity, max_nodes=self.max_nodes)
        except ProcessGone:
            if record.job is not None:
                # Our process is gone; anything it left behind is still in the job.
                record.job.terminate()
            return {
                "result": "ok",
                "process_ref": record.ref,
                "root": record.identity.as_dict(),
                "outcomes": [{"pid": record.identity.pid, "status": "exited_naturally",
                              "reason": "the process was already gone", "root": True}],
                "counts": {"exited_naturally": 1},
                "order": [record.identity.pid],
            }
        except ProcessIdentityError as exc:
            # The pid now belongs to something else. Nothing is signalled.
            raise ProcessIdentityError(
                "the pid no longer belongs to the process this host launched, so nothing "
                "was terminated",
                process_ref=record.ref, recorded=record.identity.as_dict(),
                detail=getattr(exc, "detail", {}),
            ) from exc
        receipt = terminate_tree(snapshot)
        receipt["process_ref"] = record.ref
        if record.job is not None:
            # The backstop the parent chain cannot provide: whatever the job still
            # holds, including a descendant that re-parented out of the tree, ends
            # here. It runs after the validated walk so the receipt still says what
            # was signalled and why.
            receipt["job"] = record.job.terminate()
        return receipt
