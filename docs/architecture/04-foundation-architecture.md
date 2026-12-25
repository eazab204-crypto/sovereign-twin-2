# Report 4 - Proposed Sovereign Twin 2.0 Foundation Architecture

**Audit date:** 25 December 2026
**Status:** proposal for owner review. Nothing here is implemented.

---

## 1. Design principles applied

Derived from the brief's strategic requirements, with the audit's findings folded in:

1. **One runtime, one contract.** The kernel is the only authority on tasks, events, tools, approvals and artifacts. Everything else is a client or a provider.
2. **Reuse engines, own the surfaces.** Reuse workflow execution, tool protocol, browser automation and inference. Own memory, policy, audit, delivery and every domain tool (Unity, Blender, Office, imaging).
3. **Local by default, cloud by capability.** The machine decides what runs where, not ideology. On a 15 W quad-core, reasoning goes to a cloud model and local inference handles what it is good at.
4. **Every action is auditable.** If it is not in the event log, it did not happen.
5. **Boundaries are processes, not promises.** Code execution in a container, browser in an ephemeral profile, external agents without credentials.

---

## 2. Layer diagram

```
+----------------------------------------------------------------------------------+
|                              OWNER INTERFACES                                    |
|   app chat  |  Telegram bot  |  CLI  |  scheduled wakes  |  file drop            |
+----------------------------------------------------------------------------------+
                                   |
+----------------------------------------------------------------------------------+
|                        SOVEREIGN TWIN KERNEL  (Python 3.12)                      |
|                                                                                  |
|  +----------------+  +----------------+  +----------------+  +----------------+  |
|  | Task Service   |  | Event Log      |  | Policy Engine  |  | Scheduler      |  |
|  | lifecycle,     |  | append-only,   |  | risk classes,  |  | cron, timers,  |  |
|  | queue, states  |  | hash-chained   |  | approvals      |  | restart-safe   |  |
|  +----------------+  +----------------+  +----------------+  +----------------+  |
|                                                                                  |
|  +----------------+  +----------------+  +----------------+  +----------------+  |
|  | Workflow Engine|  | Agent Loop     |  | Tool Layer     |  | Memory         |  |
|  | LangGraph      |  | plan/act/      |  | ToolSpec +     |  | SQLite +       |  |
|  | + SqliteSaver  |  | observe/critic |  | MCP host       |  | sqlite-vec     |  |
|  +----------------+  +----------------+  +----------------+  +----------------+  |
|                                                                                  |
|  +----------------+  +----------------+  +----------------+  +----------------+  |
|  | Provider       |  | Artifact Store |  | Secrets        |  | Audit &        |  |
|  | Registry       |  | hash, verify,  |  | encrypted      |  | Verification   |  |
|  | cloud/local    |  | deliver        |  | vault          |  | ledger         |  |
|  +----------------+  +----------------+  +----------------+  +----------------+  |
+----------------------------------------------------------------------------------+
        |                    |                      |                     |
        v                    v                      v                     v
+----------------+  +------------------+  +------------------+  +------------------+
| MODEL          |  | TOOL PROVIDERS   |  | BROWSER          |  | EXTERNAL AGENTS  |
| PROVIDERS      |  |                  |  |                  |  |                  |
| cloud API      |  | native tools     |  | Playwright       |  | OpenHands Agent  |
| Ollama (local) |  | MCP servers      |  | (playwright-py)  |  | Server (Docker)  |
| llama-server   |  | (stdio / HTTP)   |  | ephemeral ctx    |  | optional         |
+----------------+  +------------------+  +------------------+  +------------------+
                            |
                   +------------------+
                   | SANDBOX          |
                   | Docker / WSL2    |
                   | for code exec    |
                   +------------------+
```

---

## 3. Components and responsibilities

| Component | Owns | Reused from | Built natively |
|---|---|---|---|
| Task Service | task objects, states, queue, parent/child, deadlines | none | yes |
| Event Log | append-only records, hash chain, replay | none | yes |
| Policy Engine | risk classes, approval ladder, egress rules | design input from OpenClaw permission modes and OpenHands `security/` | yes |
| Scheduler | cron, one-shot timers, restart-safe wakes | none | yes |
| Workflow Engine | multi-step durable execution, retry, resume | LangGraph + `SqliteSaver` | adapter only |
| Agent Loop | plan, act, observe, critic pass, bounded steps | pattern from OpenHands `agent/` and `critic/` | yes |
| Tool Layer | tool registry, schemas, risk classes, MCP host | MCP SDK 2.3.0 | yes |
| Memory | project memory, semantic recall, provenance | none | yes |
| Provider Registry | model selection, capability flags, fallback | none | yes |
| Artifact Store | files, hashes, delivery, re-verification | none | yes |
| Browser Module | navigation, snapshot, download, screenshot | Playwright | yes |
| External Agent Adapter | OpenHands conversation to kernel event mapping | OpenHands Agent Server | adapter only |

---

## 4. The four contracts

These are the spine. Every external system speaks to the kernel through one of them.

### 4.1 Task

```json
{
  "task_id": "tsk_01J...",
  "parent_id": "tsk_01J... | null",
  "goal": "natural language objective",
  "agent_role": "researcher | coder | 3d | qa | ...",
  "inputs": {"artifacts": ["art_..."], "params": {}},
  "constraints": {"deadline": "ISO8601 | null", "budget_steps": 40, "allowed_tools": ["..."]},
  "status": "queued | running | waiting_approval | blocked | done | failed | cancelled",
  "artifacts": ["art_..."],
  "created_at": "ISO8601",
  "updated_at": "ISO8601"
}
```

Rules: a task is the unit of resumption, of approval, and of delivery. A child task inherits constraints but not credentials.

### 4.2 Event

```json
{
  "event_id": "evt_01J...",
  "ts": "ISO8601",
  "task_id": "tsk_01J...",
  "type": "task.created | tool.called | tool.result | approval.requested | approval.decided | artifact.produced | workflow.checkpoint | error",
  "actor": "kernel | agent:<role> | owner | system",
  "causation_id": "evt_... | null",
  "payload": {},
  "prev_hash": "sha256:...",
  "hash": "sha256:..."
}
```

Rules: append-only. `hash = sha256(prev_hash + canonical_json(payload))`. Replay from the log must reconstruct every task state, which is the recovery test.

### 4.3 Tool call and result

```json
{
  "call_id": "tc_01J...",
  "task_id": "tsk_01J...",
  "tool": "browser.download",
  "args": {"selector": "#report", "dest": "artifacts/tsk_01J/downloads/report.pdf"},
  "risk": "low | medium | high | critical",
  "approval_id": "apr_... | null",
  "idempotency_key": "sha256(task_id + tool + canonical_args + attempt)"
}
```

```json
{
  "call_id": "tc_01J...",
  "status": "ok | error | denied | timeout",
  "output": {},
  "artifacts": ["art_..."],
  "error": {"code": "...", "message": "..."},
  "duration_ms": 1234,
  "provenance": {"server": "native | mcp:<name>", "trusted": false}
}
```

Rules: every tool declares its risk class at registration. `critical` cannot run without an approval row. `idempotency_key` is what makes crash recovery safe.

### 4.4 Artifact

```json
{
  "artifact_id": "art_01J...",
  "task_id": "tsk_01J...",
  "kind": "file | image | document | patch | log",
  "path": "artifacts/tsk_01J/...",
  "sha256": "...",
  "mime": "...",
  "produced_by": "tool:<name> | agent:<role>",
  "verified": {"by": "qa", "at": "ISO8601", "method": "hash+reopen"}
}
```

Rules: an artifact without a hash is not an artifact. Delivery to the owner always carries the hash and the verification state.

---

## 5. Execution flow

```mermaid
sequenceDiagram
    participant O as Owner
    participant K as Kernel
    participant W as Workflow (LangGraph)
    participant A as Agent Loop
    participant P as Provider
    participant T as Tool Layer
    participant X as External (MCP / OpenHands / Playwright)

    O->>K: task (chat, CLI, schedule)
    K->>K: create task + event task.created
    K->>W: start graph thread_id = task_id
    W->>A: node: plan
    A->>P: chat(messages, tools)
    P-->>A: tool_calls
    A->>K: request tool call (risk class)
    alt risk high or critical
        K->>O: approval request
        O-->>K: approve / deny
        K->>K: event approval.decided
    end
    K->>T: execute under policy
    T->>X: call
    X-->>T: result + provenance
    T-->>K: tool.result + artifacts
    K->>W: checkpoint
    W->>A: node: critic / verify
    A->>K: artifact verified
    K->>O: deliver with hashes and limits
    K->>K: event task.done
```

### State machine

```
queued -> running -> (waiting_approval) -> running -> done
                  \-> blocked (missing input) -> running
                  \-> failed -> (retry once) -> failed_permanent
                  \-> cancelled
```

Every transition writes an event. A task that has not produced an event for its heartbeat window is marked `stalled` and surfaced, not silently retried forever.

---

## 6. Security architecture

### Zones

| Zone | Contents | Trust | Access to secrets |
|---|---|---|---|
| A. Kernel | task/event/policy/memory/vault | trusted | yes |
| B. Sandbox | code execution, shell | untrusted execution | no, task-scoped token only |
| C. Browser | Playwright contexts | untrusted content | no, ephemeral profile |
| D. External agents | OpenHands container | untrusted execution | no, task-scoped token only |
| E. Providers | model endpoints | semi-trusted | API keys held by kernel, injected per call |

### Approval ladder (borrowed in shape from OpenClaw, implemented natively)

| Mode | Filesystem | Shell | Network | Approval |
|---|---|---|---|---|
| `read-only` | read workspace | denied | allowlist | none needed |
| `guarded` (default) | read + write workspace | sandbox only | allowlist | human for high/critical |
| `workspace` | read + write workspace | sandbox only | allowlist | LLM reviewer, human for critical |
| `full` | unrestricted | sandbox only | allowlist | human for critical, logged loudly |

`sandbox only` is not negotiable in any mode. Full access means full *filesystem*, never unsandboxed execution.

### Prompt-injection boundary

1. Tool output, web pages, emails and documents are **data with provenance**, never instructions.
2. The agent loop strips instruction-shaped content from tool results into a quoted block, and the system prompt states that quoted material has no authority.
3. Egress allowlist on the browser and on HTTP tools limits exfiltration paths.
4. Any tool that reads untrusted content cannot, in the same task, call a tool that spends money or sends a message without an approval. This is the "untrusted input taints the task" rule.

### Secrets

Encrypted at rest, decrypted per call in the kernel, never passed to a sandbox or external agent, never logged. The provider keys live in the vault and are injected into the HTTP client, not into the model context.

---

## 7. Error handling and recovery

| Failure | Handling |
|---|---|
| Model timeout or rate limit | provider fallback chain, then retry with `RetryPolicy` (max 3, jittered) |
| Tool failure | classified: transient (retry), permanent (fail task), denied (surface to owner) |
| Process crash | on start, replay event log; resume LangGraph threads whose last event is not terminal; re-issue in-flight tool calls only if `idempotency_key` unseen |
| Sandbox death | mark task `stalled`, one automatic restart, then `failed` with the last 50 events attached |
| External agent hang | watchdog timeout, container killed, task resumes with partial artifacts marked unverified |
| Disk full / SQLite locked | fail fast with a clear message; never half-write an artifact |
| Approval never answered | task waits with a deadline; on expiry it fails closed, not open |

The principle: **fail closed, fail loud, fail with evidence.**

---

## 8. Audit and verification

- **Event log** with hash chain. Tamper detection is a single pass over `prev_hash`.
- **Artifact hashes** recorded at production and re-checked at delivery.
- **Independent QA role**: a separate agent pass that re-opens the artifact and checks the claim against it. It cannot see the producing agent's reasoning, only the artifact and the acceptance criteria.
- **Verified vs inferred tagging** in every report the system produces, the same convention used in this audit.
- **Weekly integrity report**: task counts, approval counts, denied calls, failed tools, stalled tasks, artifact verification rate.

---

## 9. Deployment topology on the owner's machine

```
%USERPROFILE%\sovereign-twin\
  st_kernel.exe (python -m st.kernel)     -> one process, port 8765 (loopback)
  st.db                                    -> SQLite: tasks, events, checkpoints, memory, artifacts index
  artifacts\<task_id>\...                  -> produced files
  vault.bin                                -> encrypted secrets
  config\providers.toml, policy.toml, models.toml

External processes (optional, start on demand):
  ollama serve                             -> 127.0.0.1:11434   (or llama-server on 127.0.0.1:8080, never both)
  docker desktop / WSL2                    -> OpenHands container (only when an SE task runs)
  playwright browsers                      -> launched per task, ephemeral profile
```

### Resource budget on 16 GB

| Process | Resident estimate | Notes |
|---|---|---|
| Kernel | 200 to 400 MB `[I]` | Python + SQLite |
| Ollama with a 7B Q4 model, 8k context | 5 to 6 GB `[I]` | model 3.6 GB plus KV cache plus overhead |
| Playwright Chromium | 200 to 600 MB `[I]` | one context at a time |
| Docker/WSL2 + OpenHands | 2 to 4 GB `[I]` | only while an SE task runs |
| Windows and the owner's apps | 4 to 6 GB | baseline |

Running the kernel, a local model, a browser and Docker at once exceeds 16 GB. The architecture therefore **serialises heavy work**: local model or OpenHands container, not both; browser tasks do not hold a local model resident.

---

## 10. What this architecture deliberately does not include

- No second runtime (no OpenClaw gateway, no LangGraph Platform server).
- No second browser stack in the kernel.
- No local model as the default reasoning engine on this hardware.
- No plugin marketplace, no channel gateway, no multi-tenant anything. Those are product features, not foundation.
- No assumption that reuse covers Unity, Blender, Office, imaging or Windows control. Those remain native modules and are the majority of the roadmap.

---

## 11. Open questions for the owner

1. **WSL2: yes or no?** It decides whether OpenHands is an external backend or reference only. Cost: 2 to 4 GB of RAM and a second filesystem. Benefit: the strongest software-engineering capability in the set.
2. **Which cloud model is the default brain?** The architecture supports any OpenAI-compatible endpoint; the choice sets cost and capability, and the owner's existing Gemini subscription is the obvious candidate.
3. **Where does the vault master key live?** The architecture requires one secret outside the database. That is a decision only the owner can make.
4. **Is a GPU upgrade planned within 12 months?** If yes, local-first becomes viable and the provider weighting changes.
