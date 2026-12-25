# Upstream component integration register

Every reused component, with the exact version, licence, the module that
integrates it, the integration method, what was changed, why, the security
considerations, and how to upgrade. Versions are the ones installed and exercised
during this build.

## 1. LangGraph

- Repository: https://github.com/langchain-ai/langgraph
- Version: `langgraph==1.2.25`, `langgraph-checkpoint-sqlite==3.1.3`
- Licence: MIT
- Integrated in: `src/sovereign_twin/workflow/graph.py`, `nodes.py`, `state.py`
- Method: official package. `StateGraph` with six nodes, conditional edges, and
  `SqliteSaver` as the checkpointer. `interrupt()` for the owner approval and
  `Command(resume=...)` for resumption.
- Local modifications: none. The graph is composed from the public API only.
- Reason: durable, resumable, stateful orchestration is exactly what LangGraph
  is; writing a graph engine would be the duplication the brief forbids.
- Security: LangGraph is not an authority. Node functions cannot execute
  anything directly; they call `ToolExecutor`, so policy and the ledger still
  apply. The checkpointer writes to its own SQLite file, which is engine state
  and is deliberately not treated as audit evidence.
- Upgrade: pin both packages together; the checkpoint schema is internal to the
  saver. Run `tests/test_workflow.py` plus the acceptance scenario after any bump.

## 2. Model Context Protocol (official Python SDK)

- Repository: https://github.com/modelcontextprotocol/python-sdk (spec:
  https://github.com/modelcontextprotocol/modelcontextprotocol)
- Version: `mcp==2.3.0`
- Licence: MIT
- Integrated in: `src/sovereign_twin/mcp_gateway/gateway.py`,
  `mcp_gateway/servers/workspace_tools.py`
- Method: official SDK on both sides. `ClientSession` over `stdio_client` for
  clients, `MCPServer` for the server used in acceptance. The async SDK runs on a
  dedicated event loop thread so the synchronous kernel can call it.
- Local modifications: none. What the gateway adds is host-side policy:
  registration, argument validation, timeouts, health and receipts.
- Reason: implementing a bespoke tool protocol would duplicate a standard and
  lose interoperability.
- Security: MCP servers are untrusted. Tool descriptions and results are data.
  A server that is not in the config cannot be started; a tool not in
  `allowed_tools` is not exposed; an unlisted tool defaults to `high` risk and
  needs approval; every result marks the task as tainted.
- Upgrade: SDK 2.x renamed `FastMCP` to `MCPServer` and uses snake_case model
  attributes (`input_schema`, `is_error`). A 1.x pin would need the old names.

## 3. Playwright

- Repository: https://github.com/microsoft/playwright
- Version: `playwright==1.66.1`, Chromium 161.0.8219.4 (headless shell)
- Licence: Apache-2.0
- Integrated in: `src/sovereign_twin/browser/playwright_engine.py`
- Method: official package, synchronous API. One browser per action, closed
  immediately.
- Local modifications: none; the adapter only wraps session lifecycle and adds a
  URL scheme guard.
- Reason: browser automation is a solved, hard problem; a second engine would be
  worse in every dimension.
- Security: navigation is limited to `http`/`https`; page text is untrusted and
  taints the task; the browser runs headless by default; screenshots are stored
  as content-addressed artifacts so they can be re-verified. `127.0.0.1` is
  reachable, which is deliberate for the controlled acceptance page and is
  recorded as a limitation.
- Upgrade: `python -m playwright install chromium` after any bump; browser builds
  and package versions move together.

## 4. OpenHands SDK

- Repository: https://github.com/OpenHands/software-agent-sdk
- Version: `openhands-sdk>=1.73,<2` (1.73.1 inspected and pinned by range),
  optional extra `.[openhands]`
- Licence: MIT
- Integrated in: `src/sovereign_twin/software/openhands_backend.py`
- Method: official package, imported lazily. `Agent` + `Conversation` with either
  `LocalWorkspace` (direct mode) or `RemoteWorkspace` (agent-server container).
  Tool set resolved through `openhands.tools.preset.default.get_default_tools`
  when `openhands-tools` is installed.
- Local modifications: none. The adapter adds scope checking, a before/after file
  hash snapshot, and a bounded iteration count.
- Reason: a software-engineering agent loop, tool set and workspace abstraction
  already exist and are mature; reimplementing them was the original mistake.
- Security: upstream requires Python >= 3.12. Direct mode is **not** a sandbox:
  the agent runs as the current OS user with that user's filesystem reach. The
  approval gate is what keeps direct mode supervised, not the workspace. Isolated
  mode depends on the agent-server container, which this build could not start.
  Sandbox-grade isolation is never claimed for direct mode.
- Upgrade: the SDK's conversation and workspace APIs are still moving; pin the
  range and re-run `python -m sovereign_twin openhands-probe` after a bump.

## 5. Ollama

- Repository: https://github.com/ollama/ollama
- Version: API client implemented against the documented HTTP API; no Python
  dependency is pinned because the server is external.
- Licence: MIT
- Integrated in: `src/sovereign_twin/providers/ollama.py`
- Method: HTTP (`/api/tags` for health, `/api/chat` for completion and streaming).
- Local modifications: not applicable.
- Reason: the local inference runtime is a service; wrapping it in a Python
  package would add a dependency without adding capability.
- Security: loopback by default; no credential; the model must be present for
  health to pass.
- Upgrade: `ollama pull <model>` and set `ST_OLLAMA_MODEL`.

## 6. jsonschema

- Repository: https://github.com/python-jsonschema/jsonschema
- Version: `jsonschema==4.26.0`, Licence MIT
- Integrated in: `policy/registry.py`, `mcp_gateway/gateway.py`
- Method: `Draft202012Validator` for registration-time schema checks and
  invocation-time argument validation.
- Local modifications: none.
- Reason: a hand-written schema subset was the archived branch's weakest part; a
  schema we cannot fully enforce must be refused, not approximated.

## 7. structlog, python-ulid, pydantic, httpx

| Package | Version | Licence | Use |
|---|---|---|---|
| `structlog` | 26.1.0 | MIT / Apache-2.0 | structured logging with a redaction processor |
| `python-ulid` | 4.0.1 | MIT | sortable identifiers |
| `pydantic` | 2.14.4 | MIT | contracts in the OpenHands adapter and settings models |
| `httpx` | 0.29.0 | BSD-3-Clause | provider HTTP clients and streaming |

## 8. Deliberately not reused: the hash-chained ledger

Searched for a drop-in replacement during the audit: append-only audit logs
exist (for example `audit-log`, transparency-log and WORM storage libraries), but
none gives this shape without bringing a server, a second datastore or a
blockchain. The requirement here is narrow: a chain over the events this kernel
already writes, verifiable offline against the same SQLite file, with a receipt
that binds a range of events to a chain head. That is about 120 lines and has no
runtime cost. Classification: **keep, ours**, with the reason recorded rather
than assumed.
