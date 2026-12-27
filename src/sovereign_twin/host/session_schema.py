"""The host's own schema (T5).

The host keeps its three tables in its own migration directory, applied by its
own runner, only when the host is enabled. That is a deliberate departure from
the plan's file list, and the reason is a conflict inside the approved design:

* A17 permits an additive migration, and the plan placed it at
  ``src/sovereign_twin/migrations/0002_host_session.sql``;
* but Phase 0's ``migrations.py`` globs that directory, and Phase 0's own test
  ``test_migrations_apply_once_and_detect_edits`` asserts that the applied list
  is exactly ``["0001_initial"]``. Adding a file there fails a Phase 0 test that
  A17 forbids editing.

So the host owns its schema instead: same additive effect, no Phase 0 file
touched, no Phase 0 test broken, and a host that is disabled never creates a
single host table.

The runner mirrors Phase 0's rules: numbered files, a recorded checksum, and an
edited migration detected rather than silently skipped.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..ids import sha256_text

HOST_MIGRATIONS_DIR = Path(__file__).with_name("migrations")

_BOOTSTRAP = """
CREATE TABLE IF NOT EXISTS host_schema_migrations (
    version    TEXT PRIMARY KEY,
    checksum   TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


def available() -> list[Path]:
    return sorted(p for p in HOST_MIGRATIONS_DIR.glob("*.sql"))


def applied(db: Any) -> dict[str, str]:
    db.execute(_BOOTSTRAP)
    return {row["version"]: row["checksum"] for row in db.query("SELECT version, checksum FROM host_schema_migrations")}


def migrate_host(db: Any, *, now: str) -> list[str]:
    """Apply pending host migrations in order. Returns the versions applied."""
    done = applied(db)
    newly: list[str] = []
    for path in available():
        version = path.stem
        sql = path.read_text(encoding="utf-8")
        checksum = sha256_text(sql)
        if version in done:
            if done[version] != checksum:
                raise RuntimeError(
                    f"host migration {version} changed after it was applied "
                    f"(recorded {done[version][:12]}, file {checksum[:12]}); add a new migration instead"
                )
            continue
        with db.transaction():
            db.execute_script(sql)
            db.execute(
                "INSERT INTO host_schema_migrations (version, checksum, applied_at) VALUES (?, ?, ?)",
                (version, checksum, now),
            )
        newly.append(version)
    return newly


def status(db: Any) -> list[dict]:
    done = applied(db)
    return [
        {"version": p.stem, "applied": p.stem in done,
         "checksum": sha256_text(p.read_text(encoding="utf-8"))[:12]}
        for p in available()
    ]
