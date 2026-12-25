"""Runtime: the composition root, the executor and crash recovery."""

from .executor import ExecutionOutcome, OperationExecutor, RegisteredTool, ToolFailure, ToolTimeout
from .idempotency import derive_arguments_digest, derive_idempotency_key
from .kernel import Kernel
from .receipt import ExecutionReceipt, build_execution_receipt
from .recovery import RecoveryReport, RecoveryService

__all__ = [
    "ExecutionOutcome",
    "ExecutionReceipt",
    "Kernel",
    "OperationExecutor",
    "RecoveryReport",
    "RecoveryService",
    "RegisteredTool",
    "ToolFailure",
    "ToolTimeout",
    "build_execution_receipt",
    "derive_arguments_digest",
    "derive_idempotency_key",
]
