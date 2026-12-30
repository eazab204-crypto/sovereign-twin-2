"""Read-only file operations inside a workspace.

The workspace decides whether a path may be touched. This module decides what
is there: the encoding, whether a byte-order mark is present, which line
endings the file uses, its digest, and whether it is too large to hand back
whole. It also holds the list of names that need an owner decision before
anyone sees their contents.

Nothing here writes, and nothing here guesses an encoding: a file that is not
valid UTF-8 is refused with the byte offset that stopped it, because decoding
it as Latin-1 and handing back mojibake is worse than saying no.
"""

from __future__ import annotations

import codecs
import fnmatch
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from datetime import datetime, timezone

from ..clock import iso
from ..errors import SovereignError

#: A file bigger than this is handed back as a prefix plus an artifact. The
#: number is a token budget, not a disk limit.
MAX_READ_BYTES = 1024 * 1024

#: Directory names never worth walking into.
SKIP_DIRS = frozenset({".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules",
                       ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", ".idea"})

#: Names whose contents need an owner decision. The read tools refuse them and
#: the approval-gated reader (WP-4) is the only way through.
SENSITIVE_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.keystore", "*.jks",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
    ".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials", ".htpasswd",
    "credentials", "credentials.json", "secrets.json", "secrets.yaml", "secrets.yml",
    ".git/config", ".git/hooks/*",
)

BOM_UTF8 = b"\xef\xbb\xbf"


class ReadError(SovereignError):
    """A file cannot be read as text, and no encoding is guessed."""


def is_sensitive(relative: str) -> bool:
    """True when the path is one of the names a read tool must not return."""
    rel = str(relative).replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    rel = rel.lstrip("/")
    name = rel.rsplit("/", 1)[-1]
    for pattern in SENSITIVE_PATTERNS:
        if "/" in pattern:
            if fnmatch.fnmatchcase(rel, pattern) or fnmatch.fnmatchcase(rel, "*/" + pattern):
                return True
        elif fnmatch.fnmatchcase(name, pattern):
            return True
    return False


def digest(path: Path) -> str:
    """The SHA-256 of the file's bytes, read in chunks so size does not matter."""
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            sha.update(chunk)
    return sha.hexdigest()


def line_endings(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    if crlf and lf:
        return "mixed"
    if crlf:
        return "crlf"
    if lf:
        return "lf"
    return "none"


def _stat(path: Path) -> os.stat_result:
    try:
        return path.stat()
    except OSError as exc:
        raise ReadError(f"cannot stat {path.name}: {exc.strerror or exc}") from exc


def read_text(path: Path, *, limit: int = MAX_READ_BYTES) -> dict:
    """Read a text file, or say exactly why it cannot be read as text."""
    if not path.exists():
        raise ReadError(f"no such file: {path.name}")
    if path.is_dir():
        raise ReadError(f"{path.name} is a directory; use file_list")
    info = _stat(path)
    size = info.st_size
    try:
        with path.open("rb") as handle:
            head = handle.read(limit + 1)
    except OSError as exc:
        # A file another process holds open is a result, not a crash.
        raise ReadError(f"cannot read {path.name}: {exc.strerror or exc}") from exc
    truncated = len(head) > limit
    if truncated:
        head = head[:limit]
    bom = head.startswith(BOM_UTF8)
    body = head[len(BOM_UTF8):] if bom else head
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        text = decoder.decode(body, final=not truncated)
    except UnicodeDecodeError as exc:
        raise ReadError(
            f"{path.name} is not valid UTF-8 (byte offset {exc.start + (3 if bom else 0)}: "
            f"{exc.reason}); the encoding is not guessed, so convert it first"
        ) from exc
    return {
        "text": text,
        "encoding": "utf-8",
        "bom": bom,
        "line_endings": line_endings(text),
        "bytes": size,
        "sha256": digest(path),
        "truncated": truncated,
        "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
        "read_bytes": len(head),
    }


def meta(path: Path) -> dict:
    """Size, modification time, digest and the link flags, without reading content."""
    info = _stat(path)
    out = {
        "size": info.st_size,
        "mtime": iso(datetime.fromtimestamp(info.st_mtime, tz=timezone.utc)),
        "is_dir": path.is_dir(),
        "is_symlink": path.is_symlink(),
        "mode": oct(info.st_mode & 0o777),
    }
    if path.is_file():
        out["sha256"] = digest(path)
    return out


def _git_ignored(root: Path, relatives: list[str]) -> set[str]:
    """The subset of these paths git reports as ignored, or nothing when git is absent."""
    if not relatives or shutil.which("git") is None:
        return set()
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "--stdin"],
            input="\n".join(relatives), capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if done.returncode not in (0, 1):
        return set()
    return {line.strip() for line in done.stdout.splitlines() if line.strip()}


def list_dir(path: Path, root: Path, *, limit: int = 500) -> dict:
    """One directory level, with sizes and whether git would ignore each entry."""
    if not path.exists():
        raise ReadError(f"no such directory: {path.name}")
    if not path.is_dir():
        raise ReadError(f"{path.name} is a file; use file_read")
    try:
        children = sorted(path.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        raise ReadError(f"cannot list {path.name}: {exc.strerror or exc}") from exc
    relatives = [child.relative_to(root).as_posix() for child in children]
    ignored = _git_ignored(root, relatives)
    entries = []
    for child, rel in zip(children, relatives):
        try:
            size = child.stat().st_size
            mode = oct(child.stat().st_mode & 0o777)
        except OSError:
            size, mode = None, None
        entries.append({
            "name": child.name,
            "path": rel,
            "kind": "dir" if child.is_dir() else "file",
            "size": size,
            "mode": mode,
            "ignored": rel in ignored,
            "sensitive": is_sensitive(rel),
        })
    truncated = len(entries) > limit
    return {
        "path": path.relative_to(root).as_posix() or ".",
        "entries": entries[:limit],
        "count": len(entries),
        "truncated": truncated,
    }


def _python_search(root: Path, query: str, *, glob: str | None, limit: int) -> list[dict]:
    hits: list[dict] = []
    needle = query.lower()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if is_sensitive(rel):
                continue
            if glob and not fnmatch.fnmatch(name, glob):
                continue
            try:
                if path.stat().st_size > 2 * 1024 * 1024:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if needle in line.lower():
                    hits.append({"path": rel, "line": number, "text": line.strip()[:400]})
                    if len(hits) >= limit:
                        return hits
    return hits


def _ripgrep_search(root: Path, query: str, *, glob: str | None, limit: int) -> list[dict]:
    command = ["rg", "--line-number", "--no-heading", "--color", "never",
               "--max-columns", "400", "--max-count", str(max(1, limit)),
               "--fixed-strings", "-e", query]
    if glob:
        command += ["-g", glob]
    command += ["."]
    done = subprocess.run(command, cwd=str(root), capture_output=True, text=True, timeout=30)
    if done.returncode not in (0, 1):
        raise ReadError(f"ripgrep failed: {done.stderr.strip()[:300]}")
    hits = []
    for raw in done.stdout.splitlines():
        parts = raw.split(":", 2)
        if len(parts) != 3:
            continue
        rel, number, text = parts
        rel = rel[2:] if rel.startswith("./") else rel
        if is_sensitive(rel):
            continue
        hits.append({"path": rel, "line": int(number) if number.isdigit() else 0, "text": text.strip()[:400]})
        if len(hits) >= limit:
            break
    return hits


def search(root: Path, query: str, *, mode: str = "content", glob: str | None = None,
           limit: int = 100) -> dict:
    """Search file contents, or file names, inside the root."""
    if not query.strip():
        raise ReadError("a search needs something to look for")
    if mode not in {"content", "path"}:
        raise ReadError(f"unknown search mode: {mode}")
    if mode == "path":
        hits = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                rel = (Path(dirpath) / name).relative_to(root).as_posix()
                if is_sensitive(rel):
                    continue
                if query.lower() in rel.lower():
                    hits.append({"path": rel})
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break
        return {"mode": mode, "engine": "walk", "hits": hits, "count": len(hits),
                "truncated": len(hits) >= limit}
    engine = "ripgrep" if shutil.which("rg") else "python"
    if engine == "ripgrep":
        hits = _ripgrep_search(root, query, glob=glob, limit=limit)
    else:
        hits = _python_search(root, query, glob=glob, limit=limit)
    return {"mode": mode, "engine": engine, "hits": hits, "count": len(hits),
            "truncated": len(hits) >= limit}
