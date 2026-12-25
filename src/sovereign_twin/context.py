"""Execution context handed to every tool handler.

A handler never reaches for global state: it receives the task identity, its
taint status, the approval that authorised it (if any) and a writer for
artifacts. That keeps handlers testable and keeps authority in the kernel.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .artifacts import Artifact, ArtifactStore
from .tasks import Task


@dataclass
class ExecutionContext:
    task: Task
    artifact_store: ArtifactStore
    approval_id: str | None = None
    operation_id: str | None = None
    attempt_id: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def task_id(self) -> str:
        return self.task.task_id

    @property
    def tainted(self) -> bool:
        return self.task.tainted

    def write_artifact(self, name: str, data: bytes, media_type: str = "application/octet-stream") -> Artifact:
        return self.artifact_store.write(name=name, data=data, task_id=self.task.task_id, media_type=media_type)
