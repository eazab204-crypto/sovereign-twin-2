# Security assumptions and limitations

Source: `st/security/`.

## What is enforced

### Deny by default

- A tool that is not in the registry cannot be described, validated or executed.
  `kernel.execute` raises `ToolNotRegistered` and nothing else happens.
- A permission that a mode does not grant is a denial, with the missing
  permissions named in the event.
- An unknown permission string cannot even be declared: the enum rejects it at
  registration.
- An unsandboxed shell cannot be registered at all, and no mode grants it.
- A tool argument that fails its JSON schema is refused before policy runs.

### Authorisation is independent of the model

Policy is computed from the registry, the mode's static grant table, the task's
recorded context and a validated owner approval. `ExecutionContext` has no field
for model output and no field for a self-declared approval. An `ActionRequest`
carrying `approved: true` fails validation, because contracts forbid unknown
fields.

### The approval ladder

| Mode | Filesystem | Shell | Network | Spend / message | Approval |
|---|---|---|---|---|---|
| `read_only` | read | denied | allowlist | denied | high and critical |
| `guarded` (default) | read + write | sandbox only | allowlist | denied | high and critical |
| `workspace` | read + write | sandbox only | allowlist | denied | critical; high expects an LLM reviewer |
| `full` | unrestricted | sandbox only | allowlist | granted | critical |

Three properties are worth stating explicitly:

1. `sandbox only` is not negotiable. `SHELL_UNSANDBOXED` exists in the enum so a
   tool asking for it is refused loudly, and it appears in no mode's grant set.
   A test asserts that for every mode.
2. Spend and message are only granted in `full`, and even there a `critical`
   action needs an owner decision. Full access means full filesystem, never
   unattended money.
3. The ladder fails closed. If a decision needs an approval and none is present,
   the verdict is `require_approval`, the action does not run, and the task moves
   to `waiting_approval`. There is no third outcome.

### Approval integrity

An approval is bound to `action_digest`, a hash of project, task, tool identity
(including the schema digest), arguments, risk and side-effect class. Validation
rejects: a decision from anything other than the owner, a decision for a
different action, a decision made before the request, and an expired approval.
All four are tested.

### Provenance and taint

Content carries its origin. Trust is a property of the origin, not of the text.
When untrusted content enters a task, the task is marked tainted and the marking
is an event, not a local variable.

The rule the architecture commits to is implemented: a tainted task cannot call a
tool that spends, sends, writes files or declares egress without an approval,
whatever the tool's risk class. A test registers a low-risk egress tool and
confirms it is blocked once the task is tainted.

Quoted or fenced external text is not treated as protection. The control is the
structural record of where the content came from.

### MCP boundary

Phase 0 does not speak MCP. It does implement the three refusals a future MCP
host must come through: an unregistered server, a tool the server did not
declare, and a tool whose schema digest changed after registration. A tool that
appears from a server defaults to `high` risk, `irreversible` side effect and
egress-capable until code says otherwise.

### Secrets

- The ledger refuses payloads that look like credentials (`SecretInPayload`).
- Logs are JSON and pass through the redactor; a secret-shaped value is masked.
- Receipts store a redacted copy of a tool's output. The caller still receives
  the live value; the audit record does not keep it.
- No credential is hardcoded anywhere. Configuration comes from the environment
  or the future vault, and example values in tests are obviously fake.

## What is assumed, not enforced

Stated here so nobody mistakes an interface for a guarantee.

| Assumption | Reality in Phase 0 |
|---|---|
| Sandboxed execution | There is no sandbox. `SHELL_SANDBOX` is a permission the policy requires; the mechanism is Phase 2 |
| Filesystem confinement | No filesystem tool exists yet. When one is added it must canonicalise paths and refuse escapes, and that test does not exist yet |
| Network egress allowlist | No network tool exists yet. Policy treats `egress` as a taint-sensitive capability, which is the hook the allowlist will use |
| Provider keys never in context | No provider is integrated. The rule is recorded for Phase 1 |
| Artifact integrity | Tasks record artifact references. There is no artifact store and no hash verification of delivered files yet |
| Vault | No secret storage. The vault master key location is an open owner decision |
| Signed checkpoints | The rows and verification exist; signing and off-box anchoring do not |

## Threat model, briefly

In scope for this milestone:

- a model or an agent proposing an action the policy does not allow;
- a tool whose schema changed after it was registered;
- an interrupted process that leaves an irreversible side effect unresolved;
- accidental or casual modification of the audit log;
- a credential accidentally passed into an event payload or a log line;
- content from outside trying to turn into instructions. The defence is that
  content never carries authority: it is data with a provenance label, and a
  tainted task needs a human before it can spend or send.

Out of scope, and not claimed:

- an attacker with write access to the database file (see the checkpoint section
  of `docs/event-ledger.md`);
- an attacker with code execution on the host;
- supply-chain compromise of the dependencies;
- side channels;
- multi-user separation. This is a single-owner personal system.
