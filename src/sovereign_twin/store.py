"""SQLite persistence.

One file, WAL mode, explicit transactions. The kernel is a single-process
writer: every write goes through `Database.transaction()`, which takes an
immediate write lock so two threads cannot interleave a read-modify-write.

Workflow checkpoints live in a separate SQLite file owned by LangGraph's
`SqliteSaver`. They are a different thing from the audit ledger and must not
be confused with it: checkpoints are mutable engine state, the ledger is
append-only evidence.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._depth = 0
        self.conn = sqlite3.connect(
            str(self.path),
            isolation_level=None,
            check_same_thread=False,
            timeout=15.0,
        )
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=15000")
        self.conn.execute("PRAGMA synchronous=NORMAL")

    # -- transactions ------------------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator["Database"]:
        """Run a block atomically. Nested calls join the outer transaction."""
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield self
                finally:
                    self._depth -= 1
                return
            self.conn.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield self
            except BaseException:
                self._depth = 0
                self.conn.execute("ROLLBACK")
                raise
            else:
                self._depth = 0
                self.conn.execute("COMMIT")

    # -- statements --------------------------------------------------------
    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, tuple(params))

    def execute_script(self, sql: str) -> None:
        """Run a multi-statement SQL script inside the caller's transaction.

        `sqlite3.executescript` issues an implicit COMMIT first, which would
        silently end a transaction this object opened. Splitting on complete
        statements keeps the script atomic with its bookkeeping row.
        """
        import sqlite3 as _sqlite3
        buffer = ""
        for line in sql.splitlines(keepends=True):
            buffer += line
            if _sqlite3.complete_statement(buffer):
                statement = buffer.strip()
                buffer = ""
                if statement:
                    self.execute(statement)

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.executemany(sql, [tuple(r) for r in rows])

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self.conn.execute(sql, tuple(params)).fetchall())

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchone()

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.query_one(sql, params)
        return None if row is None else row[0]

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # -- maintenance -------------------------------------------------------
    def backup_to(self, target: str | Path) -> Path:
        """Copy the live database to `target` using SQLite's backup API."""
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        dest = sqlite3.connect(str(target))
        try:
            with self._lock:
                self.conn.backup(dest)
        finally:
            dest.close()
        return target

    def integrity_check(self) -> str:
        return str(self.scalar("PRAGMA integrity_check"))
