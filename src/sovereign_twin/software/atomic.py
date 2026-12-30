"""Writing a file so that a failure leaves the old one intact.

A write goes to a temporary file in the same directory, is flushed and synced,
and then replaces the target in one rename. A crash before the rename leaves
the original untouched; a crash after it leaves the new file complete. There is
no moment at which the file is half written.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def write_atomic(path: Path, data: bytes, *, mode: int | None = None) -> None:
    """Replace ``path`` with ``data``, or leave it exactly as it was."""
    directory = path.parent
    handle_fd, temporary = tempfile.mkstemp(dir=str(directory), prefix=".st-write-", suffix=".tmp")
    try:
        with os.fdopen(handle_fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
