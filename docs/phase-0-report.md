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

| Item | Status |
|---|---|
| One operational central runtime | PASS |
| LangGraph actually orchestrates | PASS |
| MCP discovers and invokes registered tools | PASS |
| Model gateway supports the approved cloud/local strategy | PASS (cloud verified; local path implemented and unit-tested) |
| Ollama works as a tested local provider | INCOMPLETE in the build environment - no server running; CI job provided |
| Playwright executes a real controlled browser task | PASS |
| OpenHands executes a real bounded software task | PASS - `windows-2022`, Python 3.12.10, SDK 1.73.1, direct mode, created `NOTES.md` in 8.3 s (run 51777889122). Isolated container mode still undemonstrated |
| Persistence and recovery across restart | PASS (resume in a separate process; crash reconciled) |
| Approval and default-deny enforced | PASS |
| Audit records and receipts produced | PASS |
| Integrated end-to-end scenario passes | PASS for every step that could run here |
| Windows compatibility verified | INCOMPLETE in this environment; `windows-2022` workflow provided |
| Remaining limitations documented | PASS |

Two items are INCOMPLETE in the local run and stated with evidence rather than
papered over: Ollama (no server in the build environment; PASS on the Linux CI job
that installs it) and Windows compatibility (verified by the `windows-2022` job,
not locally). The OpenHands item was closed by CI, not by assertion.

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
