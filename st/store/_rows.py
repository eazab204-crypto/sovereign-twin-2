"""Row parsing helpers shared by the stores."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any


def parse_dt(text: str) -> datetime:
    """Parse a stored timestamp. Accepts both ``Z`` and ``+00:00`` forms."""

    value = text.replace("Z", "+00:00") if text.endswith("Z") else text
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:  # pragma: no cover - defensive
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def dump_json(value: Any) -> str:
    from ..contracts.canonical import canonical_json

    return canonical_json(value)


def load_json(text: str | None) -> Any:
    if text is None:
        return None
    return json.loads(text)


def format_dt(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()
