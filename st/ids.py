"""Typed identifiers.

Identifiers are ULIDs: 48-bit millisecond timestamp + 80 bits of randomness,
encoded in Crockford base32. They sort lexicographically by creation time, need
no coordination between processes, and are not guessable sequences. A short
type prefix (``tsk_``, ``evt_``, ...) makes a mixed log readable and lets the
contract layer reject an identifier used in the wrong place.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from typing import Annotated

from pydantic import StringConstraints

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ULID_LENGTH = 26
_ID_PATTERN = r"[0-9A-HJKMNP-TV-Z]{26}"

_LOCK = threading.Lock()
_last_ms = -1
_last_random = 0


def _encode(value: int, length: int) -> str:
    chars = []
    for _ in range(length):
        chars.append(ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def new_ulid(timestamp_ms: int | None = None) -> str:
    """Return a new ULID. Monotonic within a process, safe across processes."""

    global _last_ms, _last_random

    ms = int(time.time() * 1000) if timestamp_ms is None else int(timestamp_ms)
    with _LOCK:
        if ms == _last_ms:
            _last_random = (_last_random + 1) & ((1 << 80) - 1)
        else:
            _last_random = secrets.randbits(80)
            _last_ms = ms
        random_part = _last_random
    return _encode(ms, 10) + _encode(random_part, 16)


def new_id(prefix: str, timestamp_ms: int | None = None) -> str:
    """Return a prefixed identifier, e.g. ``tsk_01J...``."""

    return f"{prefix}_{new_ulid(timestamp_ms)}"


def typed_id(prefix: str) -> type:
    """Build an annotated string type that validates one identifier family."""

    return Annotated[
        str,
        StringConstraints(pattern=rf"^{re.escape(prefix)}_{_ID_PATTERN}$"),
    ]


ProjectId = typed_id("prj")
TaskId = typed_id("tsk")
EventId = typed_id("evt")
CorrelationId = typed_id("cor")
OperationId = typed_id("op")
AttemptId = typed_id("att")
ActionId = typed_id("act")
ApprovalId = typed_id("apr")
ReceiptId = typed_id("rcp")
CheckpointId = typed_id("ckp")
AgentId = typed_id("agt")
