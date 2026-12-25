# Architecture overview: what Phase 0 implements

The approved architecture describes a kernel with eight internal components and a
set of external providers. Phase 0 builds the part everything else attaches to,
and refuses to fake the rest.

## What exists now

```
                       +---------------------------+
   owner (tests,       |           KERNEL          |
   CLI, demo)  ------->|  registry -> policy ->    |
                       |  executor -> ledger       |
                       +---------------------------+
                          |        |          |
                   +------+   +----+----+  +--+-------------+
                   | SQLite|  | receipts|  | recovery       |
                   | WAL   |  | store   |  | service        |
                   +-------+  +---------+  +----------------+
```

| Component in the approved architecture | Phase 0 status | Module |
|---|---|---|
| Task Service | Implemented: create, transition, taint, artifacts, replay | `st/store/tasks.py` |
| Event Log | Implemented: append-only hash chain, verification, checkpoints | `st/store/events.py`, `st/store/checkpoints.py` |
| Policy Engine | Implemented: permission ladder, approvals, taint rules | `st/security/permissions.py` |
| Tool Layer | Implemented as a registry and executor; MCP boundary defined, not connected | `st/security/registry.py`, `st/security/mcp.py`, `st/runtime/executor.py` |
| Memory | Phase 0 has task and operation state only; project memory is Phase 1 | not built |
| Provider Registry | Not built. The contracts are provider-independent by construction | not built |
| Artifact Store | Artifact *references* are recorded on tasks; the store itself is Phase 2 | `Task.artifacts` |
| Scheduler | Not built. Restart-safe scheduling is Phase 3 | not built |
| Workflow Engine (LangGraph) | Approved, deliberately not installed. The kernel owns lifecycle, so LangGraph becomes a node executor behind the same contracts | not built |
| Browser Module (Playwright) | Not built | not built |
| External Agent Adapter (OpenHands) | Not built | not built |

## The boundaries that matter

**The kernel is the only authority.** A tool cannot run because a model proposed
it. It runs because the registry knows it, the schema accepts the arguments, and
policy allows it given the task's actual context. All three are data the kernel
holds, not data a model supplies.

**The ledger is the truth, the tables are projections.** Task rows exist so reads
are fast. `TaskRepository.replay` rebuilds the task from events alone, and a test
asserts the two are byte-identical. If they ever disagree, the projection is
wrong, not the log.

**The store is replaceable.** The domain contracts do not import the store. A
future Postgres or file-backed backend implements the same repository methods;
nothing in `st/contracts` changes.

**Nothing pretends.** There is no sandbox in Phase 0 and the code says so. There
is no MCP client and the code says so. Where a guarantee depends on something
that does not exist yet, `docs/security.md` lists it as an assumption rather than
a property.

## What Phase 1 adds without rework

The interfaces are already in place for:

- a provider registry behind `ExecutionContext` (no contract change needed);
- LangGraph as the workflow engine, calling the kernel's tool layer rather than
  executing tools itself;
- MCP servers through `McpToolRegistry`, which already refuses unregistered
  servers and changed schemas;
- a sandbox behind the `SHELL_SANDBOX` permission, which policy already requires
  and cannot be waived;
- artifact storage keyed by the artifact references tasks already record.
