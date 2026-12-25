"""Schema versioning and payload migration.

Two independent versions exist and they are not the same thing:

* ``CONTRACT_SCHEMA_VERSION`` - the shape of the Python models in this package.
* ``EVENT_SCHEMA_VERSION`` - the shape of an event payload as written to the
  ledger.

An event written a year ago must still replay. Payload migrators are registered
per event type and applied on read, so old rows are never rewritten in place:
the ledger is append-only, and "migrating" it means understanding it, not
editing it.
"""

from __future__ import annotations

from typing import Any, Callable

from ..errors import UnsupportedSchemaVersion

CONTRACT_SCHEMA_VERSION = 1
EVENT_SCHEMA_VERSION = 1
SUPPORTED_EVENT_SCHEMA_VERSIONS: tuple[int, ...] = (1,)

PayloadMigrator = Callable[[dict[str, Any]], dict[str, Any]]
_PAYLOAD_MIGRATIONS: dict[tuple[str, int], PayloadMigrator] = {}


def register_payload_migration(
    event_type: str, from_version: int, migrator: PayloadMigrator
) -> None:
    """Register the step that turns a v``from_version`` payload into v+1."""

    key = (event_type, from_version)
    if key in _PAYLOAD_MIGRATIONS:
        raise UnsupportedSchemaVersion(
            f"a migration for {event_type} v{from_version} is already registered",
            event_type=event_type,
            from_version=from_version,
        )
    _PAYLOAD_MIGRATIONS[key] = migrator


def migrate_event_payload(
    event_type: str,
    payload: dict[str, Any],
    from_version: int,
    to_version: int = EVENT_SCHEMA_VERSION,
) -> dict[str, Any]:
    """Walk a payload forward to ``to_version``, one registered step at a time."""

    if from_version == to_version:
        return dict(payload)
    if from_version > to_version:
        raise UnsupportedSchemaVersion(
            "downgrading an event payload is not supported; replay older code instead",
            event_type=event_type,
            from_version=from_version,
            to_version=to_version,
        )
    current = dict(payload)
    version = from_version
    while version < to_version:
        migrator = _PAYLOAD_MIGRATIONS.get((event_type, version))
        if migrator is None:
            raise UnsupportedSchemaVersion(
                f"no payload migration for {event_type} v{version} -> v{version + 1}",
                event_type=event_type,
                from_version=version,
            )
        current = migrator(current)
        version += 1
    return current


# --- migrations for payloads written before the Phase 0 contract freeze ------
#
# v0 is the 16 December 2026 prototype shape: a task payload with a bare "role"
# and no constraint or taint fields, and an action payload keyed by call_id.
# Both are migrated forward so an old database still replays.


def _task_created_v0_to_v1(payload: dict[str, Any]) -> dict[str, Any]:
    """v0 stored the task snapshot flat under ``task`` with a bare ``role``."""

    migrated = dict(payload)
    task = dict(migrated.get("task") or {})
    if "agent_role" not in task:
        task["agent_role"] = task.pop("role", "worker")
    task.setdefault("parent_task_id", None)
    task.setdefault("inputs", {})
    task.setdefault("constraints", {})
    task.setdefault("artifacts", [])
    task.setdefault("tainted", False)
    task.setdefault("taint_sources", [])
    if "correlation_id" not in task:
        raise UnsupportedSchemaVersion(
            "v0 task.created payload has no correlation_id and cannot be replayed",
            event_type="task.created",
        )
    migrated["task"] = task
    return migrated


def _action_completed_v0_to_v1(payload: dict[str, Any]) -> dict[str, Any]:
    migrated = dict(payload)
    if "action_id" not in migrated:
        migrated["action_id"] = migrated.pop("call_id", None)
    migrated.setdefault("duration_ms", 0)
    migrated.setdefault("side_effect_committed", True)
    return migrated


register_payload_migration("task.created", 0, _task_created_v0_to_v1)
register_payload_migration("action.completed", 0, _action_completed_v0_to_v1)
