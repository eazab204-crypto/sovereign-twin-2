"""Identifiers and digests.

One identifier format everywhere: a prefix plus a ULID (sortable, collision
resistant, no machine identity inside). Digests are SHA-256 over a canonical
JSON encoding, so the same action always hashes the same way.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ulid import ULID


def new_id(prefix: str) -> str:
    """Return a new prefixed identifier, e.g. ``tsk_01J...``."""
    return f"{prefix}_{ULID()}"


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no whitespace, UTF-8 preserved."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def action_digest(tool_name: str, arguments: dict, task_id: str | None) -> str:
    """Digest that binds an approval to one exact action.

    Any change to the tool, an argument value or the task produces a different
    digest, so an approval granted for one action cannot authorise another.
    """
    return sha256_text(canonical_json({"tool": tool_name, "arguments": arguments, "task": task_id}))
