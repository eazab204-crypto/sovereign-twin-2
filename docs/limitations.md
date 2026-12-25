# Known limitations and unresolved risks

Ordered by what would hurt first. Each item says what is missing, what it means
for use today, and what would close it.

## 1. The owner's laptop is untested, Windows itself is not

Windows is now measured in CI: `windows-2022`, Python 3.12.10, 145 tests passing
and the acceptance scenario green, on every push to this branch
(https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/51772526483).

What remains unmeasured is the specific machine: his own Python install, his
antivirus, his disk and his power settings. The likely failure modes there are
antivirus interference with the child processes in the crash tests and a missing
`tzdata` if he installs from a hand-written requirements list instead of the
pinned one.

**Closes it:** one run of `python -m pytest tests -q` on the laptop.

## 2. There is no sandbox

`SHELL_SANDBOX` is a permission the policy requires and cannot be waived, but
nothing enforces confinement because no shell tool exists yet. When one is added,
the sandbox has to be real: a container or a restricted token, not a path check.

**Risk today:** none, because no tool can execute code. **Risk at Phase 2:** high
if the permission is treated as the control instead of the gate.

## 3. Checkpoints are neither signed nor anchored

The rows, the verification and the fields exist. Signing and off-box storage do
not. An attacker with write access to the database file can rewrite events and
checkpoints consistently; a test demonstrates exactly that.

**Closes it:** sign the checkpoint with a key that is not in the database, and
store its digest somewhere the attacker does not control. The field names for
this are already in the schema.

## 4. Operation arguments are stored in clear

The `operations` table keeps the raw arguments because reconciliation needs them
to rebuild the request and to verify a side effect. The ledger refuses
credential-shaped payloads; the operations table does not.

**Rule for tool authors:** arguments must not carry credentials. A credential
belongs in the vault and is injected by the tool, not passed as an argument.
**Closes it:** an encrypting column or a vault handle in the argument, in Phase 4
with the vault.

## 5. Redaction is pattern-based

`find_secret_paths` and `redact` match credential-shaped key names and common
token formats. A credential in an unexpected shape would pass. This is a guard
rail, not a proof.

**Closes it:** nothing fully. Reduce the exposure by never putting secrets in
payloads, which is the rule the ledger enforces.

## 6. Taint does not propagate through artifacts

A task accumulates provenance. Content that passes through an artifact into
another task does not carry its taint with it yet. Sensitive-data tags (personal
data, financial data) are defined in the same structure but not propagated.

**Risk:** a later task could act on content whose origin is untrusted without
knowing it. **Closes it:** artifact records that carry provenance, in Phase 2.

## 7. One writer, one file

SQLite serialises writers. That is correct for one kernel process and fine for
the owner's machine. It is not a multi-process or multi-user design, and WAL on a
network drive is unsafe. Keep the database on a local disk.

## 8. No scheduler, provider, workflow engine or artifact store

Phase 0 defines the interfaces those need and nothing more. A scheduled task, a
model call, a LangGraph node and a delivered file are all Phase 1+.

## 9. The "LLM reviewer" step is a flag, not an implementation

In `workspace` mode a high-risk action is marked `requires_llm_review` and allowed.
Nothing performs that review yet, so the effective behaviour is "high risk runs
without a human in workspace mode". Treat `guarded` as the safe default until the
reviewer exists. This is the sharpest edge in the current policy table.

## 10. Approvals do not expire on their own

Expiry is enforced when an approval is used. There is no background sweep that
marks stale pending approvals as expired, so a pending approval sits in the table
until someone looks.

## 11. No rate limiting

Nothing limits how fast events can be appended or operations started. On a single
owner machine that is acceptable; a runaway loop could fill the disk.

## 12. Python 3.12 is not exercised

The code targets 3.10+ and avoids 3.11-only syntax. Behaviour on 3.12 is expected
to be identical and has not been measured.

## 13. Not covered by tests at all

- Two processes writing concurrently to one database.
- Multi-day soak, memory growth, file-handle leaks.
- Power loss at each individual write (the design assumes `synchronous=FULL` is
  enough; it is not measured here).
- A malicious tool handler. The kernel assumes a registered tool is code the
  owner trusts.
