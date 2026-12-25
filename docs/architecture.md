# Unified architecture

One runtime, one authority, upstream engines underneath. The kernel decides, the
ledger records, and every external engine is a capability it calls.

```
owner (CLI / app chat)
        |
        v
+---------------------------------------------------------------+
| Sovereign Twin runtime  (src/sovereign_twin/app.py)           |
|                                                               |
|  task lifecycle        policy + approvals      artifact store  |
|  (tasks.py)            (policy/)               (artifacts.py)  |
|                                                               |
|  workflow: LangGraph   execution: ToolExecutor  ledger: hash   |
|  (workflow/)           (execution/executor.py)  chain          |
|                                                               |
|  provider gateway      MCP gateway             recovery        |
|  (providers/)          (mcp_gateway/)          (execution/)    |
+---------------------------------------------------------------+
      |              |               |               |
      v              v               v               v
 free-tier cloud   MCP servers    Playwright     OpenHands SDK
 models + Ollama   (stdio/http)   (Chromium)     (local or remote)
```

## Ownership

| Concern | Owner | Why |
|---|---|---|
| What may run | `PolicyEngine` + `ToolRegistry` | One place, default deny |
| Who approved it | `ApprovalService` | Bound to the action digest, single use |
| What happened | `EventLedger` | Append-only, hash-chained, verifiable |
| Whether it happened twice | `OperationService` | Logical operation vs attempt |
| Whether it happened at all | `RecoveryService` | Uncertain means uncertain |
| Workflow shape and resumption | LangGraph | Upstream, not reimplemented |
| Tool transport and discovery | MCP SDK through `MCPGateway` | Upstream protocol, kernel-side policy |
| Browser and software execution | Playwright, OpenHands | Upstream engines behind adapters |
| Model choice and fallback | `ModelGateway` | Free tier only, explicit fallback |

## The single execution path

```
ToolExecutor.execute(task, tool, args)
  1. registry.require(tool)            -> unknown tool: refused
  2. policy.evaluate(...)              -> schema, risk, taint, approvals
  3. idempotency lookup                -> committed: return cached result
  4. approval validation               -> digest-bound, single use
  5. operations.plan / begin_attempt   -> recorded before the effect
  6. handler(ctx, args)                -> Playwright, MCP, OpenHands, artifacts
  7. operations.commit                 -> result digest recorded
  8. verifier (if declared)            -> independent check
  9. ledger events at every step
```

Nothing outside `ToolExecutor` calls a handler. The CLI, the LangGraph nodes and
the tests all go through it, so the same rules apply to every entry point.

## Boundaries

- LangGraph owns graph state, not authority. Node functions never touch a shell,
  a browser or a file: they call the executor.
- MCP servers are untrusted processes. Their tool descriptions and results are
  data; their tools are registered by the kernel with a risk class before use.
- OpenHands runs the agent with its own model and tools. It receives a scoped
  directory and an instruction, and the kernel verifies what changed afterwards.
- The browser is a separate process with an ephemeral context, opened per action
  and closed immediately.
