"""Kernel exceptions.

Every failure the kernel raises deliberately is an :class:`StError` subclass
with a stable ``code``. Codes are what policy, receipts and the event ledger
record; the message is for humans. No exception in this package is swallowed:
callers either handle a specific subclass or let it propagate.
"""

from __future__ import annotations

from typing import Any


class StError(Exception):
    """Base class for every deliberate kernel failure."""

    code = "st.error"

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.detail:
            payload["detail"] = self.detail
        return payload

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"[{self.code}] {self.message}"


# --- contract and state violations -------------------------------------------


class ContractViolation(StError):
    code = "st.contract.violation"


class InvalidTransition(ContractViolation):
    code = "st.contract.invalid_transition"


class UnsupportedSchemaVersion(ContractViolation):
    code = "st.contract.unsupported_schema_version"


# --- ledger and storage ------------------------------------------------------


class StoreError(StError):
    code = "st.store.error"


class MigrationError(StoreError):
    code = "st.store.migration_failed"


class LedgerIntegrityError(StoreError):
    code = "st.store.ledger_integrity"


class SecretInPayload(StoreError):
    code = "st.store.secret_in_payload"


# --- security ----------------------------------------------------------------


class SecurityViolation(StError):
    code = "st.security.violation"


class ToolNotRegistered(SecurityViolation):
    code = "st.security.tool_not_registered"


class PermissionDenied(SecurityViolation):
    code = "st.security.permission_denied"


class ApprovalRequired(SecurityViolation):
    code = "st.security.approval_required"


class ApprovalInvalid(SecurityViolation):
    code = "st.security.approval_invalid"


class SchemaConflict(SecurityViolation):
    code = "st.security.schema_conflict"


class UnregisteredServer(SecurityViolation):
    code = "st.security.unregistered_server"


class UnknownTool(SecurityViolation):
    code = "st.security.unknown_tool"


class SchemaMismatch(SecurityViolation):
    code = "st.security.schema_mismatch"


# --- execution and recovery --------------------------------------------------


class ExecutionError(StError):
    code = "st.execution.error"


class ReconciliationRequired(ExecutionError):
    code = "st.execution.reconciliation_required"


class OperationTerminal(ExecutionError):
    code = "st.execution.operation_terminal"
