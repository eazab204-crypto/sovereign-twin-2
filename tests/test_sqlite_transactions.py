"""SQLite behaviour: transactions, durability, backup and integrity."""

from __future__ import annotations

import sqlite3

import pytest

from st.contracts.identity import ActorIdentity
from st.errors import StoreError
from st.ids import new_id
from st.store.events import EventLedger
from st.store.sqlite_db import Database

ACTOR = ActorIdentity.kernel("tests")


def test_wal_mode_is_enabled(bare_db) -> None:
    row = bare_db.query_one("PRAGMA journal_mode")
    assert row[0].lower() == "wal"


def test_integrity_check_passes(bare_db) -> None:
    assert bare_db.integrity_check() == "ok"


def test_commit_persists_across_connections(db_path, clock) -> None:
    first = Database(db_path, clock=clock)
    first.migrate()
    ledger = EventLedger(first, clock=clock)
    project_id = new_id("prj")
    ledger.append(
        event_type="task.created",
        actor=ACTOR,
        project_id=project_id,
        correlation_id=new_id("cor"),
        payload={"note": "one"},
    )
    first.close()

    second = Database(db_path, clock=clock)
    try:
        assert EventLedger(second, clock=clock).count() == 1
    finally:
        second.close()


def test_rollback_discards_the_whole_block(bare_db) -> None:
    with pytest.raises(RuntimeError):
        with bare_db.transaction():
            bare_db.execute(
                "INSERT INTO projects (project_id, name, created_at, created_by) VALUES (?,?,?,?)",
                (new_id("prj"), "ghost", "2026-01-01T00:00:00+00:00", "{}"),
            )
            raise RuntimeError("boom")
    assert bare_db.query_one("SELECT COUNT(*) AS c FROM projects")["c"] == 0


def test_nested_transaction_rolls_back_only_the_inner_block(bare_db) -> None:
    with bare_db.transaction():
        bare_db.execute(
            "INSERT INTO projects (project_id, name, created_at, created_by) VALUES (?,?,?,?)",
            (new_id("prj"), "outer", "2026-01-01T00:00:00+00:00", "{}"),
        )
        with pytest.raises(RuntimeError):
            with bare_db.transaction():
                bare_db.execute(
                    "INSERT INTO projects (project_id, name, created_at, created_by) VALUES (?,?,?,?)",
                    (new_id("prj"), "inner", "2026-01-01T00:00:00+00:00", "{}"),
                )
                raise RuntimeError("inner fails")
    names = [row["name"] for row in bare_db.query_all("SELECT name FROM projects")]
    assert names == ["outer"]


def test_foreign_keys_are_enforced(bare_db) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        bare_db.execute(
            """
            INSERT INTO tasks (task_id, project_id, parent_task_id, status, agent_role,
                               correlation_id, state, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                new_id("tsk"),
                new_id("prj"),
                None,
                "queued",
                "worker",
                new_id("cor"),
                "{}",
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
            ),
        )


def test_backup_reproduces_the_ledger(kernel, tmp_path) -> None:
    project_id = kernel.system_project.project_id
    for index in range(4):
        kernel.ledger.append(
            event_type="task.created",
            actor=ACTOR,
            project_id=project_id,
            correlation_id=new_id("cor"),
            payload={"index": index},
        )
    original_head = kernel.ledger.head()
    original_count = kernel.ledger.count()

    backup_path = kernel.db.backup_to(tmp_path / "backup" / "st-backup.db")
    assert backup_path.exists()

    restored = Database(backup_path)
    try:
        assert restored.integrity_check() == "ok"
        restored_ledger = EventLedger(restored)
        assert restored_ledger.count() == original_count
        assert restored_ledger.head() == original_head
        assert restored_ledger.verify_chain().ok
    finally:
        restored.close()


def test_unknown_table_is_a_real_error(bare_db) -> None:
    with pytest.raises(sqlite3.OperationalError):
        bare_db.query_one("SELECT * FROM table_that_does_not_exist")


def test_store_errors_are_not_swallowed(bare_db) -> None:
    with pytest.raises(StoreError):
        with bare_db.transaction("IMMEDIATE"):
            bare_db.execute("SELECT 1")
            raise StoreError("explicit failure")
