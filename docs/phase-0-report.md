# Sovereign Twin 2.0 - Phase 0 (reuse-first) report

Branch `phase-0-reuse-first`, built on `main`. The archived from-scratch
implementation stays on `phase-0-foundation` at `4f56a39`, untouched.

## 1. What this is

A kernel plus five upstream engines:

- **LangGraph** orchestrates stateful, resumable workflows.
- **MCP (official SDK)** is the tool protocol, behind a gateway that owns
  registration, permission, validation, timeouts and receipts.
- **Playwright** is the browser.
- **OpenHands SDK** is the software-engineering backend, in direct or container
  mode.
- **Ollama** is the local inference fallback, behind a provider gateway whose
  default is a free-tier cloud model.

Sovereign Twin owns what none of them can: identity and project context, the task
lifecycle, one policy boundary, approvals bound to an action digest, an
at-most-once execution protocol, a hash-chained audit ledger, receipts, and crash
reconciliation.

## 2. The eighteen deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Reuse-first source implementation | `src/sovereign_twin/` |
| 2 | Unified architecture documentation | `docs/architecture.md` |
| 3 | Upstream component integration register | `docs/integration-register.md` |
| 4 | Dependency and licence register | `docs/dependency-license-register.md` |
| 5 | Model provider configuration | `docs/model-providers.md`, `.env.example` |
| 6 | LangGraph integration | `src/sovereign_twin/workflow/`, `docs/langgraph-integration.md` |
| 7 | MCP gateway implementation | `src/sovereign_twin/mcp_gateway/`, `docs/mcp-gateway.md` |
| 8 | OpenHands adapter | `src/sovereign_twin/software/openhands_backend.py`, `docs/openhands-adapter.md` |
| 9 | Playwright adapter | `src/sovereign_twin/browser/`, `docs/playwright-adapter.md` |
| 10 | Persistence and recovery | `src/sovereign_twin/execution/`, `docs/persistence-recovery.md` |
| 11 | Security and approval implementation | `src/sovereign_twin/policy/`, `docs/security-approval.md` |
| 12 | Windows installation guide | `docs/windows-install.md` |
| 13 | Environment example without secrets | `.env.example` |
| 14 | Automated tests | `tests/` (61 tests) |
| 15 | End-to-end acceptance report | `docs/acceptance-report.md` |
| 16 | Performance and resource report | `docs/performance.md` |
| 17 | Known limitations and unresolved risks | `docs/limitations.md` |
| 18 | Commit hash and changed-files summary | `docs/changed-files.md` |

## 3. Definition of done, honestly

The decision is computed by `sovereign_twin.acceptance.gate` from the artifacts of
three jobs, not from a badge and not from a single run. Statuses are PASS, FAIL,
INCOMPLETE and SKIPPED; a capability is required or optional; a FAIL anywhere is
never overridden by a PASS elsewhere.

| Capability | Required | Status | Proven by |
|---|---|---|---|
| single_runtime | yes | PASS | unified scenario |
| langgraph_orchestration | yes | PASS | interrupt plus resume in a separate process |
| mcp_gateway | yes | PASS | MCP server ready, tool invoked |
| model_gateway | yes | PASS | a real provider answered a real request |
| playwright | yes | PASS | a real Chromium page read |
| persistence_recovery | yes | PASS | checkpoint resume plus crash reconciliation, no duplicate effect |
| approval_and_default_deny | yes | PASS | high-risk action paused, owner decision consumed |
| audit_and_receipts | yes | PASS | ledger and receipts verify |
| end_to_end | yes | PASS | scenario finished, every step verified |
| windows_compatibility | yes | PASS | `windows-2022` job |
| ollama_inference | yes | PASS | Linux job: real inference from `qwen2.5:0.5b` |
| openhands | yes | PASS | dedicated job: SDK 1.73.1 executed a bounded task and created `NOTES.md` |
| cloud_provider | no | SKIPPED | no credential in CI; optional |
| isolated_openhands_mode | no | SKIPPED | no container was started; optional |

Aggregate decision at `84c1329`: **ACCEPTED**, 12 PASS, 0 FAIL, 0 INCOMPLETE, 2 SKIPPED
(both optional), computed by the `Phase 0 release gate` workflow from the artifacts
of the three jobs of that commit. The generated evidence is
`docs/acceptance-report.md`.

What that decision does *not* claim: a cloud model answered (no credential in
CI), the isolated container mode works, Ollama runs on a Windows runner, or the
owner's laptop has been tested. Each of those is stated where it belongs.

## 4. Decisions worth knowing

- **Model default is configuration, not a constant.** `gemini-2.5-flash` now
  answers 404 for this key; `gemini-flash-lite-latest` answered. OpenRouter's free
  `nvidia/nemotron-3.5-super-vl:free` answered in 1.2 s and is the strongest free
  model verified here. Both are recorded in `docs/model-providers.md`.
- **No paid route exists in any adapter.** Quota exhaustion falls back; it never
  upgrades.
- **OpenHands direct mode is the default and is documented as unsandboxed.** The
  container mode is one flag away and refuses to run when its endpoint is missing.
- **The ledger is ours.** No upstream provides a hash chain over the events this
  kernel already writes, verifiable offline, with receipts; the audit found
  candidates that all bring a server or a second datastore.
- **Checkpoints and the ledger are separate files on purpose.** One is engine
  state that gets rewritten; the other is evidence that must not be.

## 5. What Phase 1 should do next

1. Run the acceptance scenario on the owner's Windows machine and on a 3.12 CI
   runner with the OpenHands extra, and record the result.
2. Install Ollama on the target machine and re-run to close the local-fallback
   item.
3. Replace the CLI approval prompt with a real approver surface (app chat or
   Telegram), keeping the digest binding.
4. Add an egress allowlist for the browser and an HTTP-transport test for MCP.
5. Encrypt secrets at rest (the vault work from the earlier repository).
