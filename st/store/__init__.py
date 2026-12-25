"""Persistence: SQLite, migrations, the event ledger and the operation store.

The store owns durability and nothing else. It has no opinion about models,
tools or policy, and the domain contracts do not know it exists: the kernel
passes plain contracts in and gets plain contracts out, which is what makes the
backend replaceable later.
"""

from .approvals import ApprovalStore
from .checkpoints import CheckpointStore
from .events import ChainFailure, ChainVerification, EventLedger
from .migrations import MIGRATIONS, Migration, MigrationReport
from .operations import OperationRecord, OperationStore
from .receipts import ReceiptStore
from .sqlite_db import Database
from .tasks import ProjectRepository, TaskRepository

__all__ = [
    "ApprovalStore",
    "ChainFailure",
    "ChainVerification",
    "CheckpointStore",
    "Database",
    "EventLedger",
    "MIGRATIONS",
    "Migration",
    "MigrationReport",
    "OperationRecord",
    "OperationStore",
    "ProjectRepository",
    "ReceiptStore",
    "TaskRepository",
]
