"""Schema migrations.

A migration is a numbered SQL file next to this module. The runner records a
SHA-256 of each applied file, so an edited migration is detected instead of
being silently skipped. Applied migrations are never rewritten: a fix is a new
file, which keeps an existing database and its evidence intact.
"""

from __future__ import annotations

from pathlib import Path

from .ids import sha256_text
from .store import Database

MIGRATIONS_DIR = Path(__file__).with_name("migrations")

_BOOTSTRAP = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    TEXT PRIMARY KEY,
    checksum   TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


def available() -> list[Path]:
    return sorted(p for p in MIGRATIONS_DIR.glob("*.sql"))


def applied(db: Database) -> dict[str, str]:
    db.execute(_BOOTSTRAP)
    return {row["version"]: row["checksum"] for row in db.query("SELECT version, checksum FROM schema_migrations")}


def migrate(db: Database, *, now: str) -> list[str]:
    """Apply pending migrations in order. Returns the versions applied."""
    done = applied(db)
    newly: list[str] = []
    for path in available():
        version = path.stem
        sql = path.read_text(encoding="utf-8")
        checksum = sha256_text(sql)
        if version in done:
            if done[version] != checksum:
                raise RuntimeError(
                    f"migration {version} changed after it was applied "
                    f"(recorded {done[version][:12]}, file {checksum[:12]}); add a new migration instead"
                )
            continue
        with db.transaction():
            db.execute_script(sql)
            db.execute(
                "INSERT INTO schema_migrations (version, checksum, applied_at) VALUES (?, ?, ?)",
                (version, checksum, now),
            )
        newly.append(version)
    return newly


def status(db: Database) -> list[dict]:
    done = applied(db)
    return [
        {"version": p.stem, "applied": p.stem in done, "checksum": sha256_text(p.read_text(encoding="utf-8"))[:12]}
        for p in available()
    ]
