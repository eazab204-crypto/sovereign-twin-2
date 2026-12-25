"""Secret detection and redaction.

Two directions, one rule: secrets do not get into the ledger and do not get into
logs.

* :func:`find_secret_paths` is used by the ledger on write. If a payload looks
  like it carries a credential, the append is refused. Refusing is deliberate:
  a redacted secret in an audit log is still a lie about what happened, and the
  caller has a bug worth fixing.
* :func:`redact` is used by the logger. Logs must never block on a mistake, so
  there it masks and carries on.
"""

from __future__ import annotations

import re
from typing import Any

#: Full-match key names that mean "this value is a credential".
_SECRET_KEY = re.compile(
    r"(?i)^("
    r"api[_-]?key|apikey|"
    r"token|access[_-]?token|refresh[_-]?token|auth[_-]?token|bearer[_-]?token|.*_token|"
    r"secret|client[_-]?secret|.*_secret|"
    r"password|passwd|pwd|"
    r"authorization|auth[_-]?header|"
    r"credentials?|"
    r"private[_-]?key|access[_-]?key|signing[_-]?key|master[_-]?key|"
    r"session[_-]?cookie|cookie"
    r")$"
)

#: Value shapes that are credentials whatever the key is called.
_SECRET_VALUE = (
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

REDACTED = "[REDACTED]"


def looks_like_secret_key(key: str) -> bool:
    return bool(_SECRET_KEY.match(key))


def looks_like_secret_value(value: str) -> bool:
    return any(pattern.search(value) for pattern in _SECRET_VALUE)


def find_secret_paths(obj: Any, prefix: str = "") -> list[str]:
    """Return dotted paths of anything that looks like a credential."""

    found: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, str) and value and looks_like_secret_key(str(key)):
                found.append(path)
                continue
            found.extend(find_secret_paths(value, path))
    elif isinstance(obj, (list, tuple)):
        for index, item in enumerate(obj):
            found.extend(find_secret_paths(item, f"{prefix}[{index}]"))
    elif isinstance(obj, str):
        if looks_like_secret_value(obj):
            found.append(prefix or "<value>")
    return found


def redact(obj: Any) -> Any:
    """Return a copy of ``obj`` with credentials masked. Never raises."""

    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for key, value in obj.items():
            if isinstance(value, str) and value and looks_like_secret_key(str(key)):
                out[key] = REDACTED
            else:
                out[key] = redact(value)
        return out
    if isinstance(obj, (list, tuple)):
        return [redact(item) for item in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def redact_text(text: str) -> str:
    for pattern in _SECRET_VALUE:
        text = pattern.sub(REDACTED, text)
    return text
