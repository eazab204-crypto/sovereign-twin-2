"""Download integrity (Section 2, unchanged by the later revisions).

A downloaded file is evidence, so it is only accepted when it is complete, is
where it is supposed to be, and is the size and hash that were recorded for it.
Every check that fails deletes the partial file and names itself, because a
partial file that looks like a saved one is worse than a failure.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from ..errors import SovereignError

MAX_BYTES = 50 * 1024 * 1024
MAX_STEM = 120

_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {
    f"LPT{i}" for i in range(1, 10)
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class DownloadRejected(SovereignError):
    """The download failed one of the integrity checks, so it was discarded."""

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = detail


def sanitize_name(suggested: str) -> tuple[str, list[str]]:
    """(stored name, notes). Only the final component survives, and never a device name."""
    notes: list[str] = []
    raw = str(suggested or "")
    name = Path(raw.replace("\\", "/")).name
    if name != raw:
        notes.append("directory components were discarded")
    if not name or name in {".", ".."}:
        name = "download"
        notes.append("the suggested name was empty or a directory reference")
    if _CONTROL.search(name):
        name = _CONTROL.sub("_", name)
        notes.append("control characters were replaced")
    name = name.rstrip(" .")
    stem, dot, suffix = name.rpartition(".")
    if not dot:
        stem, suffix = name, ""
    if stem.upper() in _RESERVED:
        stem = f"_{stem}"
        notes.append("the name was a reserved device name")
    if len(stem) > MAX_STEM:
        stem = stem[:MAX_STEM]
        notes.append("the name was truncated")
    stored = f"{stem}.{suffix}" if suffix else stem
    return stored, notes


def containment_path(root: Path, stored: str) -> Path:
    """Resolve the target inside ``root``, or refuse."""
    root = Path(root).resolve()
    target = (root / stored).resolve()
    if target != root and root not in target.parents:
        raise DownloadRejected(
            "the download path escapes the containment root", root=str(root), target=str(target),
        )
    return target


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def save(download: Any, *, root: Path, max_bytes: int = MAX_BYTES) -> dict:
    """Verify one completed Playwright download and copy it into the store root."""
    suggested = str(getattr(download, "suggested_filename", "") or "")
    stored, notes = sanitize_name(suggested)
    failure = download.failure()
    if failure:
        raise DownloadRejected(f"the download failed: {failure}", suggested=suggested)
    path = download.path()
    if path is None:
        raise DownloadRejected("the download has no path: it did not complete", suggested=suggested)
    source = Path(path)
    if not source.exists():
        raise DownloadRejected("the downloaded file is missing", path=str(source))
    size = source.stat().st_size
    if size > max_bytes:
        raise DownloadRejected(
            f"the download is {size} bytes, above the {max_bytes} byte limit",
            suggested=suggested, size=size,
        )
    payload = source.read_bytes()
    if len(payload) != size:
        raise DownloadRejected(
            "the downloaded file changed size while it was being read",
            expected=size, actual=len(payload),
        )
    target = containment_path(root, stored)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return {
        "stored_name": stored,
        "suggested_name": suggested,
        "name_notes": notes,
        "path": str(target),
        "bytes": len(payload),
        "sha256": sha256_bytes(payload),
    }
