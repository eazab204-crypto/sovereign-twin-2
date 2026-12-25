"""A real MCP server: notes inside one directory.

Built on the official SDK's `MCPServer`. It is deliberately boring - write a
note, read it back, list them, hash a file - because its job is to prove that
the gateway can discover and invoke a third-party-shaped tool over the protocol,
not to be interesting.

Run it directly:

    python -m sovereign_twin.mcp_gateway.servers.workspace_tools --notes-dir ./notes
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from mcp.server.mcpserver import MCPServer

_NOTES_DIR = Path("./notes")

server = MCPServer(
    "sovereign-workspace-tools",
    version="1.0.0",
    instructions="File utilities scoped to a single notes directory.",
)


def _safe(name: str) -> Path:
    candidate = (_NOTES_DIR / name).resolve()
    root = _NOTES_DIR.resolve()
    if root not in candidate.parents and candidate != root:
        raise ValueError(f"path escapes the notes directory: {name}")
    return candidate


@server.tool()
def write_note(name: str, content: str) -> dict:
    """Write a UTF-8 text note into the notes directory."""
    _NOTES_DIR.mkdir(parents=True, exist_ok=True)
    path = _safe(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"path": path.name, "sha256": digest, "bytes": len(content.encode("utf-8"))}


@server.tool()
def read_note(name: str) -> dict:
    """Read a note back, with its SHA-256."""
    path = _safe(name)
    if not path.exists():
        raise FileNotFoundError(name)
    data = path.read_bytes()
    return {"name": path.name, "content": data.decode("utf-8"), "sha256": hashlib.sha256(data).hexdigest()}


@server.tool()
def list_notes() -> dict:
    """List the notes that exist."""
    if not _NOTES_DIR.exists():
        return {"notes": []}
    return {"notes": sorted(p.name for p in _NOTES_DIR.glob("*.txt"))}


@server.tool()
def sha256_file(path: str) -> dict:
    """Hash a file inside the notes directory."""
    target = _safe(path)
    if not target.exists():
        raise FileNotFoundError(path)
    return {"path": target.name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--notes-dir", default="./notes")
    args = parser.parse_args()
    global _NOTES_DIR
    _NOTES_DIR = Path(args.notes_dir).resolve()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
