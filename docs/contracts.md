# Core contracts

Every contract is a frozen Pydantic model with `extra="forbid"`. Frozen means a
validated contract cannot be edited in place; forbid means an unknown field is a
validation error, so nothing can smuggle an `approved: true` into a request.
Timestamps are timezone-aware and normalised to UTC on validation.

Source: `st/contracts/`.

## Identifiers

All identifiers are ULIDs with a type prefix: 48-bit millisecond timestamp plus
80 bits of randomness, Crockford base32. They sort by creation time, need no
coordination between processes and are not guessable sequences. The prefix makes
a mixed log readable and lets the contract layer reject an identifier used in the
wrong place.

| Type | Prefix | Used for |
|---|---|---|
| `ProjectId` | `prj_` | a project |
| `TaskId` | `tsk_` | a task |
| `EventId` | `evt_` | one ledger event |
| `CorrelationId` | `cor_` | one owner-visible request, spans tasks |
| `OperationId` | `op_` | one logical operation, must happen at most once |
| `AttemptId` | `att_` | one try at an operation, unique per try |
| `ActionId` | `act_` | one action request |
| `ApprovalId` | `apr_` | one approval |
| `ReceiptId` | `rcp_` | one receipt |
| `CheckpointId` | `ckp_` | one integrity checkpoint |
| `AgentId` | `agt_` | one agent identity |

## Task

`Task` is the unit of resumption, approval and delivery.

| Field | Type | Notes |
|---|---|---|
| `task_id`, `project_id`, `parent_task_id` | ids | a child inherits constraints, not credentials |
| `goal` | 1..4000 chars | empty is rejected |
| `agent_role` | slug | `worker`, `researcher`, `coder`, ... |
| `inputs` | object | free-form, JSON-serialisable |
| `constraints` | `TaskConstraints` | deadline, step budget, tool allowlist, max risk |
| `status` | `TaskStatus` | see the lifecycle below |
| `artifacts` | tuple of references | references only; the artifact store is Phase 2 |
| `tainted`, `taint_sources` | bool, provenance kinds | must agree, both are set by the kernel together |
| `correlation_id`, `created_at`, `updated_at` | ids, timestamps | `updated_at` equals the timestamp of the event that changed the task, which is what makes replay exact |

### Lifecycle

```
queued -> running -> waiting_approval -> running -> done
                 \-> blocked  -> running
                 \-> stalled  -> running | failed
                 \-> failed | cancelled
done, failed, cancelled are terminal and have no outgoing transitions
```

Any transition outside the table raises `InvalidTransition` with the current
state, the requested state and the states that were allowed. The table lives in
`ALLOWED_TRANSITIONS` and a test asserts every status has an entry.

## Identity

| Contract | Purpose |
|---|---|
| `ActorIdentity` | who acted: `owner`, `kernel:<component>`, `agent:<role>`, `system`, `tool`, `external` |
| `AgentIdentity` | a worker the kernel delegates to, with a typed `agent_id` and a role |
| `ToolIdentity` | the tool a request targets, pinned to the schema digest it was registered with, plus its risk class and side-effect class |

Pinning the schema digest is what stops a tool whose schema changed underneath an
approved action from running as if nothing happened.

## Provenance and trust

`Provenance(kind, trust, source_ref)` labels one piece of content by origin.
Default trust per origin:

| Origin | Default trust |
|---|---|
| `owner_instruction`, `system_policy` | trusted |
| `agent_output`, `model_summary`, `tool_output` | semi-trusted |
| `browser_content`, `file_document`, `mcp_response`, `external_agent_output` | untrusted |

Trust is decided by origin, never by reading the text. Quoting or fencing
external content is formatting; this is the control.

## Execution context and the identifier triple

`ExecutionContext` carries everything policy needs and nothing it does not:
project, task, agent, owner, permission mode, correlation ids, deadline, whether
execution is sandboxed, the accumulated taint, and the task's tool allowlist. It
has no field for model output and no field for a self-declared approval.

`CorrelationIds` keeps the three identifiers apart:

- `correlation_id`: one owner-visible request, spans tasks.
- `logical_operation_id`: one operation that must happen at most once.
- `attempt_id`: one try, unique per try, never an input to the idempotency key.

## Action request, result and receipt

| Contract | Answers |
|---|---|
| `ActionRequest` | what is about to happen, with risk, side-effect class, identifiers and the pinned tool schema |
| `ExecutionResult` | what the tool returned, with its provenance and transport |
| `ActionReceipt` | the kernel's record that it happened, bound to the hash of the ledger event that proves it |

`ActionRequest.action_digest()` hashes project, task, tool identity, arguments,
risk and side-effect class. An approval is bound to that digest, so approving one
action cannot authorise a different one.

Status and body must agree: `error`, `timeout` and `denied` require an error
body, and a success must not carry one. A receipt whose `finished_at` precedes
its `started_at` is rejected.

## Approvals

`ApprovalRequest` records what needs a human: the action, its digest, the risk,
the reason and an optional expiry.

`ApprovalDecision` is accepted only from an `owner` actor, and only as
`approved` or `denied`. `validate_decision` then checks the decision belongs to
the request, covers the same action digest, was made after the request and has
not expired. Every one of those failures raises `ApprovalInvalid`.

## Failure and recovery state

`FailureInfo` classifies a failure: `transient`, `permanent`, `denied`,
`timeout`, `integrity`, `unknown`, plus whether a retry is safe.

`RecoveryStatus` carries the reconciliation state: `not_required`,
`needs_reconciliation`, `reconciled_succeeded`, `reconciled_not_executed`,
`requires_manual_review`. The last two are not errors. They are honest
statements about what the kernel can and cannot prove.

## Event envelope

`EventEnvelope` is specified in `docs/event-ledger.md`. In short: identity, type,
schema version, sequence, UTC timestamp, local timezone and offset, actor,
project, task, correlation, logical operation, attempt, payload, previous hash
and current hash.

## Versioning

Two versions exist and they are not the same thing.

- `CONTRACT_SCHEMA_VERSION` (1) is the shape of the Python models.
- `EVENT_SCHEMA_VERSION` (1) is the shape of an event payload as written.

Old payloads are migrated on read, never rewritten in place. Registered
migrations exist for the two v0 shapes the prototype produced
(`task.created`, `action.completed`). A payload with no migration path, or a
request to downgrade, raises `UnsupportedSchemaVersion`.

## What the contracts deliberately do not contain

- No provider, model or framework names. Nothing in `st/contracts` imports
  LangGraph, MCP, Playwright or an HTTP client.
- No file paths, host names or credentials.
- No artifact bytes: tasks carry references, and a receipt carries the hash of
  the event that produced the artifact.
