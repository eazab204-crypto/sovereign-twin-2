"""Idempotency identifiers.

The rule, stated once and enforced by construction:

    idempotency_key = H(project, logical_operation, tool, arguments)

The attempt is deliberately absent. A retry of the same logical operation
therefore produces the same key and cannot execute twice, while two genuinely
separate operations with identical arguments produce different keys and both run.
"""

from __future__ import annotations

from typing import Any

from ..contracts.canonical import hash_document

KEY_VERSION = 1


def derive_idempotency_key(
    *,
    project_id: str,
    logical_operation_id: str,
    tool_name: str,
    arguments: dict[str, Any],
) -> str:
    return hash_document(
        {
            "key_version": KEY_VERSION,
            "project_id": project_id,
            "logical_operation_id": logical_operation_id,
            "tool_name": tool_name,
            "arguments": arguments,
        }
    )


def derive_arguments_digest(tool_name: str, arguments: dict[str, Any]) -> str:
    return hash_document({"tool_name": tool_name, "arguments": arguments})
