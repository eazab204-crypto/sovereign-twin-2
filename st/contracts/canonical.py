"""Canonical serialisation and hashing.

One byte representation, used for every hash in the kernel. Keys sorted, no
insignificant whitespace, UTF-8, no ASCII escaping, NaN rejected. If two
components disagree about canonicalisation the hash chain is worthless, so
there is exactly one implementation and everything imports it.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

HASH_PREFIX = "sha256:"


def canonical_json(value: Any) -> str:
    """Deterministic JSON text for ``value``."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_document(value: Any) -> str:
    """``sha256:`` digest of the canonical serialisation of ``value``."""

    return HASH_PREFIX + sha256_hex(canonical_bytes(value))


def is_hash(value: object) -> bool:
    if not isinstance(value, str) or not value.startswith(HASH_PREFIX):
        return False
    digest = value[len(HASH_PREFIX) :]
    return len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
