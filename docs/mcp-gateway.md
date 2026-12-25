# MCP gateway

The gateway is the only path from the kernel to an MCP tool. It uses the official
SDK for the protocol and adds the part the protocol leaves to the host.

## Registration

Servers are declared in `ST_MCP_CONFIG`:

```json
{"servers": [{
  "name": "workspace",
  "transport": "stdio",
  "command": "{python}",
  "args": ["-m", "sovereign_twin.mcp_gateway.servers.workspace_tools", "--notes-dir", "./data/notes"],
  "allowed_tools": ["write_note", "read_note", "list_notes"],
  "tools": {"write_note": {"risk": "medium", "side_effect": "write", "requires_approval": false}}
}]}
```

- `{python}` resolves to the interpreter running the kernel, so one config works
  on Windows and Linux.
- A server that is not in the file cannot be started.
- A tool not in `allowed_tools` is never exposed, even if the server lists it.
- A tool with no policy entry is registered as `high` risk with approval
  required. Absence means "not allowed", never "allowed with defaults".

## Lifecycle

`start()` opens each server on a private event loop thread, initialises the
session, lists tools and records `mcp.server_registered` (or
`mcp.server_failed`) in the ledger. `stop()` closes the sessions. Health is a
real `send_ping` per server, not a cached status.

## Invocation

```
policy (risk, approval, taint)
  -> gateway.call(server, tool, args)
       -> schema validation against the tool's own inputSchema
       -> asyncio.wait_for(call_tool(...), timeout)
       -> error mapping (is_error -> MCPToolFailed)
       -> structured content, or JSON parsed from text
  -> operation record, ledger events, receipt
```

Every MCP result is marked `untrusted_output`, which taints the task. That is what
stops a page or a tool result from authorising the next action by itself.

## Server used in acceptance

`mcp_gateway/servers/workspace_tools.py` is a real server built on the SDK's
`MCPServer`, exposing four tools scoped to one directory. It exists to prove
discovery and invocation over the protocol, not to be interesting.
