"""SQLite connection, transactions, migrations, backup and integrity.

Choices worth knowing about:

* WAL, ``synchronous=FULL`` and ``BEGIN IMMEDIATE`` for every write. Durability
  over throughput: this database is the audit record, and losing the last
  committed event to a power cut is not an acceptable trade.
* One connection per thread, created lazily. No connection is shared across
  threads, so no lock ordering bugs inside ``sqlite3`` itself.
* Busy contention is retried with backoff, then surfaced as a real error. The
  kernel never silently drops a write.
"""

from __future__ import annotations

import random
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ..clock import Clock, SystemClock
from ..errors import MigrationError, StoreError
from .migrations import MIGRATIONS, MigrationReport, checksum


class Database:
    def __init__(
        self,
        path: str | Path,
        *,
        timeout: float = 15.0,
        clock: Clock | None = None,
        busy_retries: int = 10,
    ) -> None:
        self.path = Path(path) if str(path) != ":memory:" else Path(":memory:")
        self.timeout = timeout
        self.clock = clock or SystemClock()
        self.busy_retries = busy_retries
        self._local = threading.local()
        self._memory_conn: sqlite3.Connection | None = None
        self._memory_lock = threading.RLock()
        self._depth = threading.local()
        if self.path.parent and str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)

    # --- connections ---------------------------------------------------------

    @property
    def is_memory(self) -> bool:
        return str(self.path) == ":memory:"

    def _new_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.path),
            timeout=self.timeout,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(f"PRAGMA busy_timeout={int(self.timeout * 1000)}")
        return conn

    @property
    def connection(self) -> sqlite3.Connection:
        if self.is_memory:
            with self._memory_lock:
                if self._memory_conn is None:
                    self._memory_conn = self._new_connection()
                return self._memory_conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._new_connection()
            self._local.conn = conn
        return conn

    # --- transactions --------------------------------------------------------

    @contextmanager
    def transaction(self, mode: str = "IMMEDIATE") -> Iterator[sqlite3.Connection]:
        """Run a block inside one transaction.

        Nested calls join the outer transaction through a savepoint, so a
        service method can call another one without half-committing.
        """

        conn = self.connection
        depth = getattr(self._depth, "value", 0)
        if depth:
            name = f"sp_{depth}"
            conn.execute(f"SAVEPOINT {name}")
            self._depth.value = depth + 1
            try:
                yield conn
            except BaseException:
                conn.execute(f"ROLLBACK TO {name}")
                conn.execute(f"RELEASE {name}")
                self._depth.value = depth
                raise
            else:
                conn.execute(f"RELEASE {name}")
                self._depth.value = depth
            return

        attempt = 0
        while True:
            try:
                conn.execute(f"BEGIN {mode}")
                break
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() and attempt < self.busy_retries:
                    attempt += 1
                    time.sleep(min(0.05 * (2**attempt), 0.5) * (0.5 + random.random()))
                    continue
                raise StoreError(f"could not begin transaction: {exc}", mode=mode) from exc

        self._depth.value = 1
        try:
            yield conn
        except BaseException:
            self._depth.value = 0
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:  # pragma: no cover - rollback of a broken transaction
                pass
            raise
        else:
            self._depth.value = 0
            conn.execute("COMMIT")

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        return self.connection.execute(sql, params)

    def query_one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        return self.connection.execute(sql, params).fetchone()

    def query_all(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        return list(self.connection.execute(sql, params).fetchall())

    # --- schema --------------------------------------------------------------

    def current_version(self) -> int:
        try:
            row = self.query_one("SELECT MAX(version) AS v FROM schema_migrations")
        except sqlite3.OperationalError:
            return 0
        if row is None or row["v"] is None:
            return 0
        return int(row["v"])

    def migrate(self, target: int | None = None) -> MigrationReport:
        """Apply every pending migration up to ``target`` (default: latest)."""

        target = MIGRATIONS[-1].version if target is None else target
        applied: list[int] = []
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        current = self.current_version()
        if current > target:
            raise MigrationError(
                "database is newer than this build", database=current, build=target
            )
        for migration in MIGRATIONS:
            if migration.version <= current or migration.version > target:
                continue
            if migration.version != current + 1:
                raise MigrationError(
                    "migration chain has a gap",
                    expected=current + 1,
                    found=migration.version,
                )
            self._apply(migration.up, migration, direction="up")
            applied.append(migration.version)
            current = migration.version
        return MigrationReport(
            applied=tuple(applied), current_version=current, target_version=target
        )

    def rollback_to(self, target: int = 0) -> MigrationReport:
        """Reverse migrations down to ``target``. Used by tests and by recovery."""

        current = self.current_version()
        reverted: list[int] = []
        for migration in reversed(MIGRATIONS):
            if migration.version > current or migration.version <= target:
                continue
            self._apply(migration.down, migration, direction="down")
            self.connection.execute(
                "DELETE FROM schema_migrations WHERE version = ?", (migration.version,)
            )
            reverted.append(migration.version)
            current = migration.version - 1
        return MigrationReport(
            applied=(), reverted=tuple(reverted), current_version=current, target_version=target
        )

    def _apply(self, script: str, migration, *, direction: str) -> None:
        stamp = self.clock.now().isoformat()
        checksum_value = checksum(migration)
        script_body = script
        if direction == "up":
            script_body += (
                "\nINSERT INTO schema_migrations (version, name, checksum, applied_at) "
                f"VALUES ({migration.version}, '{migration.name}', '{checksum_value}', '{stamp}');"
            )
        try:
            self.connection.executescript(
                "BEGIN IMMEDIATE;\n" + script_body + "\nCOMMIT;"
            )
        except sqlite3.Error as exc:
            try:
                self.connection.execute("ROLLBACK")
            except sqlite3.Error:  # pragma: no cover
                pass
            raise MigrationError(
                f"migration {migration.version} ({migration.name}) failed going {direction}: {exc}",
                version=migration.version,
                direction=direction,
            ) from exc

    # --- integrity, backup, shutdown ----------------------------------------

    def integrity_check(self) -> str:
        row = self.connection.execute("PRAGMA integrity_check").fetchone()
        return str(row[0]) if row else "unknown"

    def foreign_key_check(self) -> list[sqlite3.Row]:
        return list(self.connection.execute("PRAGMA foreign_key_check").fetchall())

    def backup_to(self, destination: str | Path) -> Path:
        """Consistent copy of the database using ``VACUUM INTO``."""

        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        self.connection.execute("VACUUM INTO ?", (str(target),))
        return target

    def close(self) -> None:
        if self.is_memory:
            with self._memory_lock:
                if self._memory_conn is not None:
                    self._memory_conn.close()
                    self._memory_conn = None
            return
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None
