# Security and approvals

## Threat model

| Threat | Control |
|---|---|
| A model asks for a tool that does not exist | Registry: unknown tool refused before any handler is reachable |
| A model asks for a known tool with bad arguments | JSON Schema validation, Draft 2020-12, at the boundary |
| A page or MCP result tells the agent to do something | Taint: the task is marked, and write/send/spend/irreversible actions escalate to `high` and need approval |
| An approval is reused for a different action | Approvals are bound to a SHA-256 digest of tool + arguments + task |
| An approval is replayed | Single use: consumption is recorded and checked |
| The system approves itself | `decide()` refuses `agent`, `kernel`, `system`, `model` and blank identities |
| A crash repeats a payment or a message | Operation records and recovery; uncertain is never re-run |
| Someone edits the audit log | Hash chain: any change is detected at the first divergence |
| A receipt is fabricated after the fact | Receipts bind an event range to a chain head; verification re-reads the chain |

## Risk ladder

| Risk | Meaning | Approval |
|---|---|---|
| `low` | read, or a local artifact | no |
| `medium` | write to a scoped location | no, unless the task is tainted |
| `high` | irreversible, outbound, or tainted write | yes |
| `critical` | spend, or anything the owner marks | yes |

If approvals are disabled (`ST_APPROVALS_ENABLED=false`), actions that would need
one are **denied**, not allowed. Failing closed is the only safe reading of
"approvals off".

## What this is not

- Direct-mode OpenHands is not sandboxed: the agent runs as the OS user. The
  approval gate is the control, not the filesystem.
- The browser can reach loopback addresses, which the controlled acceptance page
  relies on. A hostile page on localhost is in scope of the threat model, and
  Phase 1 should add an egress allowlist.
- Code inside the same Python process can, in principle, import the internals
  directly. The boundary is architectural, not an OS-level security boundary.
  Running untrusted third-party code belongs in a container, not in this process.
- Secrets live in environment variables and are redacted from logs by a
  structlog processor. They are not encrypted at rest by this repository.
