"""Artifact store: content-addressed files produced by tasks."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .clock import iso
from .ids import new_id, sha256_bytes
from .store import Database


@dataclass(frozen=True)
class Artifact:
    artifact_id: str
    task_id: str | None
    name: str
    path: str
    sha256: str
    byte_size: int
    media_type: str
    created_at: str

    def to_dict(self) -> dict:
        return {
            "artifact_id": self.artifact_id,
            "task_id": self.task_id,
            "name": self.name,
            "path": self.path,
            "sha256": self.sha256,
            "byte_size": self.byte_size,
            "media_type": self.media_type,
            "created_at": self.created_at,
        }


class ArtifactStore:
    def __init__(self, db: Database, root: str | Path):
        self.db = db
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def write(self, *, name: str, data: bytes, task_id: str | None = None,
              media_type: str = "application/octet-stream") -> Artifact:
        digest = sha256_bytes(data)
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
        path = self.root / f"{digest[:16]}-{safe}"
        path.write_bytes(data)
        artifact = Artifact(new_id("art"), task_id, name, str(path), digest, len(data), media_type, iso())
        self.db.execute(
            "INSERT INTO artifacts (artifact_id, task_id, name, path, sha256, byte_size, media_type, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (artifact.artifact_id, task_id, name, artifact.path, digest, len(data), media_type, artifact.created_at),
        )
        return artifact

    def verify(self, artifact_id: str) -> dict:
        row = self.db.query_one("SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,))
        if row is None:
            return {"ok": False, "reason": "unknown artifact"}
        path = Path(row["path"])
        if not path.exists():
            return {"ok": False, "reason": "file missing", "path": row["path"]}
        actual = sha256_bytes(path.read_bytes())
        return {"ok": actual == row["sha256"], "expected": row["sha256"], "actual": actual, "path": row["path"]}

    def get(self, artifact_id: str) -> Artifact | None:
        row = self.db.query_one("SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,))
        if row is None:
            return None
        return Artifact(row["artifact_id"], row["task_id"], row["name"], row["path"], row["sha256"],
                        row["byte_size"], row["media_type"], row["created_at"])

    def for_task(self, task_id: str) -> list[Artifact]:
        return [self.get(r["artifact_id"]) for r in
                self.db.query("SELECT artifact_id FROM artifacts WHERE task_id = ? ORDER BY created_at", (task_id,))]
