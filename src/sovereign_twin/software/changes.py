"""The change set: which paths this task has actually changed.

The git write tools stage and commit only what this file names. A path the owner
had already dirtied before the task started is not in the set, so a commit can
never carry it. The set is recorded in the ledger, not in memory, so it survives
a restart and can be read back by a reviewer.
"""

from __future__ import annotations

from ..ledger import EventLedger

CHANGED = "software.path_changed"


def record(ledger: EventLedger, *, task_id: str, path: str, operation: str) -> None:
    ledger.append(CHANGED, task_id=task_id, payload={"path": path, "operation": operation})


def for_task(ledger: EventLedger, task_id: str) -> list[str]:
    """Every path this task changed, in the order it first changed them."""
    seen: dict[str, None] = {}
    for event in ledger.events(task_id=task_id, types=[CHANGED]):
        path = (event.payload or {}).get("path")
        if path:
            seen.setdefault(path, None)
    return list(seen)


def require_member(ledger: EventLedger, task_id: str, path: str) -> None:
    from ..errors import PolicyDenied

    if path not in for_task(ledger, task_id):
        raise PolicyDenied(
            f"{path} was not changed by this task; a git write tool only touches the task's own change set",
            tool="software.git_stage",
            detail={"path": path},
        )
