"""Central MCP gateway.

Why a gateway rather than letting the model talk to MCP servers: the kernel has
to see every tool call in order to authorise it, validate it, time it out and
record it. The gateway is that chokepoint.

It uses the official SDK (`mcp`) for transport and protocol, and adds only what
the protocol deliberately leaves to the host: registration, permission,
argument validation, timeouts, health and receipts.

The sessions live on a dedicated event loop thread, because the SDK is async and
the kernel is synchronous. Nothing else about the design is custom.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from jsonschema import Draft202012Validator

from ..errors import ConfigurationError, MCPToolFailed, MCPUnavailable, PolicyDenied
from .config import MCPServerConfig

READY = "ready"
FAILED = "failed"
STOPPED = "stopped"


class _LoopThread:
    """A private asyncio loop so the SDK's async sessions survive sync callers."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="mcp-gateway-loop", daemon=True)
        self._started = False

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def start(self) -> None:
        if not self._started:
            self._thread.start()
            self._started = True

    def submit(self, coro, timeout: float | None = None):
        if not self._started:
            raise MCPUnavailable("gateway loop is not running")
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return future.result(timeout)

    def stop(self) -> None:
        if self._started:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self._thread.join(timeout=10)
            self._started = False


@dataclass
class MCPServerStatus:
    name: str
    status: str
    transport: str
    tools: list[dict] = field(default_factory=list)
    error: str | None = None
    latency_ms: float = 0.0
    server_info: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "transport": self.transport,
            "tools": [t["name"] for t in self.tools],
            "error": self.error,
            "latency_ms": round(self.latency_ms, 1),
            "server_info": self.server_info,
        }


class MCPGateway:
    def __init__(self, configs: list[MCPServerConfig], *, tool_timeout_s: float = 30.0):
        self.configs = {c.name: c for c in configs if c.enabled}
        self.tool_timeout_s = tool_timeout_s
        self._loop = _LoopThread()
        self._stacks: dict[str, AsyncExitStack] = {}
        self._sessions: dict[str, Any] = {}
        self._status: dict[str, MCPServerStatus] = {}
        self._started = False

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> list[MCPServerStatus]:
        if self._started:
            return list(self._status.values())
        self._loop.start()
        self._started = True
        for config in self.configs.values():
            self._status[config.name] = self._connect(config)
        return list(self._status.values())

    def _connect(self, config: MCPServerConfig) -> MCPServerStatus:
        started = time.monotonic()
        try:
            status = self._loop.submit(self._open(config), timeout=60.0)
        except Exception as exc:  # noqa: BLE001 - a broken server is a status, not a crash
            status = MCPServerStatus(config.name, FAILED, config.transport,
                                     error=f"{type(exc).__name__}: {exc}",
                                     latency_ms=(time.monotonic() - started) * 1000)
        status.latency_ms = (time.monotonic() - started) * 1000
        self._status[config.name] = status
        return status

    async def _open(self, config: MCPServerConfig) -> MCPServerStatus:
        from mcp import ClientSession, StdioServerParameters

        stack = AsyncExitStack()
        if config.transport == "stdio":
            from mcp.client.stdio import stdio_client

            params = StdioServerParameters(command=config.command, args=config.args,
                                           env=config.env or None, cwd=config.cwd)
            read, write = await stack.enter_async_context(stdio_client(params, errlog=sys.stderr))
        else:
            from mcp.client.streamable_http import streamable_http_client

            read, write, _ = await stack.enter_async_context(
                streamable_http_client(config.url, headers=config.headers or None)
            )
        session = await stack.enter_async_context(ClientSession(read, write))
        info = await session.initialize()
        listing = await session.list_tools()
        tools = []
        for tool in listing.tools:
            schema = getattr(tool, "input_schema", None) or {"type": "object", "properties": {}}
            if config.allowed_tools is not None and tool.name not in config.allowed_tools:
                continue
            tools.append({
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": schema,
                "server": config.name,
            })
        self._stacks[config.name] = stack
        self._sessions[config.name] = session
        server_info = getattr(info, "server_info", None)
        return MCPServerStatus(
            name=config.name, status=READY, transport=config.transport, tools=tools,
            server_info={"name": getattr(server_info, "name", ""), "version": getattr(server_info, "version", "")},
        )

    def stop(self) -> None:
        for name, stack in list(self._stacks.items()):
            try:
                self._loop.submit(stack.aclose(), timeout=10.0)
            except Exception:  # noqa: BLE001 - shutdown is best effort
                pass
        self._stacks.clear()
        self._sessions.clear()
        if self._started:
            self._loop.stop()
            self._started = False

    def __enter__(self) -> "MCPGateway":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    # -- introspection -----------------------------------------------------
    def servers(self) -> list[dict]:
        return [status.to_dict() for status in self._status.values()]

    def ready_servers(self) -> list[str]:
        return [name for name, status in self._status.items() if status.status == READY]

    def tools(self) -> list[dict]:
        out: list[dict] = []
        for status in self._status.values():
            if status.status == READY:
                out.extend(status.tools)
        return out

    def tool_schema(self, server: str, tool: str) -> dict:
        for status in self._status.values():
            if status.name != server:
                continue
            for entry in status.tools:
                if entry["name"] == tool:
                    return entry["input_schema"]
        raise PolicyDenied(f"tool {tool} is not exposed by server {server}", tool=tool)

    def health(self, name: str | None = None) -> dict:
        names = [name] if name else list(self.configs)
        report: dict[str, dict] = {}
        for server in names:
            session = self._sessions.get(server)
            if session is None:
                report[server] = {"ok": False, "detail": self._status.get(server).error if self._status.get(server) else "not connected"}
                continue
            started = time.monotonic()
            try:
                self._loop.submit(session.send_ping(), timeout=self.tool_timeout_s)
                report[server] = {"ok": True, "latency_ms": round((time.monotonic() - started) * 1000, 1)}
            except Exception as exc:  # noqa: BLE001
                report[server] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
        return report

    # -- invocation --------------------------------------------------------
    def call(self, server: str, tool: str, arguments: dict, *, timeout_s: float | None = None) -> dict:
        if server not in self.configs:
            raise PolicyDenied(f"mcp server not registered: {server}")
        status = self._status.get(server)
        if status is None or status.status != READY:
            raise MCPUnavailable(f"mcp server {server} is not ready: {getattr(status, 'error', 'unknown')}")
        schema = self.tool_schema(server, tool)
        validator = Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(arguments), key=lambda e: list(e.path))
        if errors:
            raise PolicyDenied(
                f"arguments failed MCP schema validation for {server}/{tool}",
                tool=tool,
                detail={"errors": [{"path": "/".join(str(p) for p in e.path), "message": e.message} for e in errors[:10]]},
            )
        session = self._sessions[server]
        timeout = timeout_s or self.tool_timeout_s
        started = time.monotonic()
        try:
            result = self._loop.submit(
                asyncio.wait_for(session.call_tool(tool, arguments), timeout=timeout), timeout=timeout + 5
            )
        except asyncio.TimeoutError as exc:
            raise MCPToolFailed(f"mcp tool {server}/{tool} timed out after {timeout}s") from exc
        except Exception as exc:  # noqa: BLE001
            raise MCPUnavailable(f"mcp call {server}/{tool} failed: {type(exc).__name__}: {exc}") from exc
        latency = (time.monotonic() - started) * 1000
        text_parts = [getattr(c, "text", "") for c in getattr(result, "content", [])]
        structured = getattr(result, "structured_content", None)
        is_error = bool(getattr(result, "is_error", False))
        text = "\n".join(p for p in text_parts if p)
        data = structured
        if data is None and text.strip():
            # Servers that return a plain dict may report it only as text.
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = None
        payload = {
            "server": server,
            "tool": tool,
            "is_error": is_error,
            "text": text,
            "structured": structured,
            "data": data,
            "latency_ms": round(latency, 1),
        }
        if is_error:
            raise MCPToolFailed(f"mcp tool {server}/{tool} reported an error: {payload['text'][:300]}")
        return payload
