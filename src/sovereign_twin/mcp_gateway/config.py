"""MCP server registry file.

Servers are declared in one JSON file. A server that is not in this file cannot
be started, and a tool that is not in a server's `tools` map is registered as
high risk and needs an approval. That is the deny-by-default rule: absence from
the file means "not allowed", never "allowed with defaults".
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import ConfigurationError


@dataclass
class MCPToolPolicy:
    risk: str = "high"
    side_effect: str = "write"
    requires_approval: bool | None = None
    description: str | None = None


@dataclass
class MCPServerConfig:
    name: str
    transport: str = "stdio"          # "stdio" | "http"
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    url: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    tools: dict[str, MCPToolPolicy] = field(default_factory=dict)
    allowed_tools: list[str] | None = None   # None = every tool the server exposes
    enabled: bool = True

    def validate(self) -> None:
        if self.transport not in {"stdio", "http"}:
            raise ConfigurationError(f"mcp server {self.name}: unknown transport {self.transport}")
        if self.transport == "stdio" and not self.command:
            raise ConfigurationError(f"mcp server {self.name}: stdio transport needs a command")
        if self.transport == "http" and not self.url:
            raise ConfigurationError(f"mcp server {self.name}: http transport needs a url")

    def policy_for(self, tool: str) -> MCPToolPolicy:
        return self.tools.get(tool, MCPToolPolicy())


def _expand(value: str) -> str:
    """`{python}` resolves to the interpreter running the kernel.

    A bare `python` is not on PATH everywhere (it is not, for example, in the
    Linux CI image), and hard-coding an interpreter path would not survive a
    Windows install either. The placeholder keeps one config file portable.
    """
    return value.replace("{python}", sys.executable)


def load_configs(path: str | Path | None) -> list[MCPServerConfig]:
    if path is None:
        return []
    path = Path(path)
    if not path.exists():
        raise ConfigurationError(f"mcp config not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries = raw.get("servers", raw if isinstance(raw, list) else [])
    configs: list[MCPServerConfig] = []
    for entry in entries:
        tools = {
            name: MCPToolPolicy(**value) if isinstance(value, dict) else MCPToolPolicy()
            for name, value in (entry.get("tools") or {}).items()
        }
        config = MCPServerConfig(
            name=entry["name"],
            transport=entry.get("transport", "stdio"),
            command=_expand(entry["command"]) if entry.get("command") else None,
            args=[_expand(a) for a in (entry.get("args") or [])],
            env=dict(entry.get("env") or {}),
            cwd=entry.get("cwd"),
            url=entry.get("url"),
            headers=dict(entry.get("headers") or {}),
            tools=tools,
            allowed_tools=entry.get("allowed_tools"),
            enabled=bool(entry.get("enabled", True)),
        )
        config.validate()
        configs.append(config)
    names = [c.name for c in configs]
    if len(names) != len(set(names)):
        raise ConfigurationError("mcp config contains duplicate server names")
    return configs
