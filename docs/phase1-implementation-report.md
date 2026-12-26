# Phase 1 — Implementation Report

Branch `phase-0-reuse-first`, 26 commits from the Phase 0 baseline `7e924d7`.
Every commit is authored as the owner; nothing is authored as an agent.

This report says what was built, at which evidence class, and what was not built.
It is deliberately boring about claims: where a thing has not run, it says so.

## The shape of the work

```
T0 probe -> T1 settings -> T2 smoke (E3, owner) -> T3 seam -> T4 refs
      -> T5 worker/guard/availability/activity -> T5-I gate
      -> T6 five tools + entry point -> T7 verifiers -> T8 classifier
      -> T9 native suite -> T5-A (open) -> T10 CI
```

Phase 0 is untouched. The host is a package under `src/sovereign_twin/host/`
with its own entry point, its own schema directory and its own settings class.
The one place where the host could have reached into Phase 0 — the migration
directory — is recorded as a deviation and resolved without editing anything
(see the limitations document).

## Task by task

| Task | Commit | What it added | Evidence |
|---|---|---|---|
| T0 | `92c83f9` | `scripts/phase1/t0_playwright_probe.py`: ten steps that measure the inherited Playwright risk on his machine | E1 + **E3** (`b6b0663`) |
| T1 | `a9c3cc5` | `host/config.py`: settings off by default; the five approved pins with `sys_platform=="win32"` markers; licence rows; 18 tests | E1 |
| T2 | `a248de7`, `4b4d751` | `scripts/phase1/t2_pywinauto_smoke.py`: win32/uia enumeration, typing, a hung child killed and confirmed dead | E1 + **E3** (`1bfb21f`) |
| T3 | `a85af5a` | `host/windows_backend.py`, `host/errors.py`: the six-method provider seam, the error taxonomy, the read path, refusal off Windows | E1 |
| T4 | `941c432` | `host/windows_refs.py`: refs as hashes of the element, staleness refused before input, refs scoped to a task | E1 |
| T5 | `e49d991` … `02fe755` | availability grant, host schema, guard and job controller, the eighteen containment tests, worker protocol, presence-only activity, suspended spawn | E1 |
| T5-I | `8a5a2ad`, `8468ea9`, `da1dba2` | the closed exempt set, the durable lease row, the canonical test names, and the assembly that maps all thirteen invariants to the tests that measure them | E1 |
| T6 | `e29d826` | `host/windows_tools.py`, `host/cli.py`, `host/__main__.py`: five ToolSpecs, the separate entry point, `admit()` so act and launch share one gate | E1 |
| T7 | `5b9ffce` | five verifiers, the `effect: "unknown"` shape, the baseline comparison, the pre-action screenshot | E1 |
| T8 | `e62a9ed` | `host/policy.py`: the per-call classifier on the existing approval ladder | E1 |
| T9 | `6db5317` | `host/test_app.py` and `tests/test_host_native.py`: the controlled window, the twelve scenarios, N1–N5, the kill-quarantine test | **written, not run** |
| T5-A | — | — | **blocked on E3** |
| T10 | `fa4dbed` | `.github/workflows/windows-host.yml`, `host/acceptance.py`: the Windows host job and the capability that fails when the native suite did not execute | written, not run |

Documentation: `docs/phase1-test-evidence.md`, `docs/phase1-known-limitations.md`,
this report, and the T0/T1 records committed earlier.

## What the design asked for, and what was done

**The Runtime stays the sole authority.** Every host action is a registered
ToolSpec, so it passes the same `PolicyEngine`, the same `ToolExecutor`, the same
approval ladder and the same ledger as every Phase 0 tool. The host adds a
classifier in front of the engine by subclassing it; it does not add a second
decision path.

**One desktop, one action at a time.** The guard holds at most one outstanding
request, refuses rather than queues, terminates the whole job on a deadline, and
will not leave `suspect` until the child is confirmed dead. Recovery requires
recorded evidence; quarantine is durable.

**The owner's desktop is lent, not taken.** The availability grant is a row, not a
flag in memory; the only writer is the owner command; expiry is evaluated at every
dispatch; activity can revoke and never grant; exactly two read tools are exempt.
The lease is a row too, with the holding pid recorded, so a lease left by a dead
process is released by recovery as a ledger event instead of blocking the desktop
forever.

**A successful call is not a verified outcome.** Each tool has a verifier that
asks the desktop, not the provider. An action that leaves the desktop unchanged is
`effect_unknown`, fails verification, and is never retried. A post-condition that
was already true proves nothing, and the handler records the baseline so the
verifier can say so.

**Nothing new was pulled in.** The five approved pins only, all Windows-only in
the metadata. The vendored OpenAdapt observer is presence-only, carries its
upstream licence and a NOTICE, and is used through a narrow adapter; the
hand-written detector remains the fallback.

## Deviations, all recorded

1. The host migration lives at `host/migrations/0001_host_session.sql`, not at the
   plan's `migrations/0002_host_session.sql`, because Phase 0's own migration test
   pins the applied list to `["0001_initial"]`.
2. The test app is reached at `python -m sovereign_twin.host.test_app`, not
   `python -m sovereign_twin host-test-app`, because the latter needs a Phase 0
   `cli.py` edit.
3. The T8 classifier lives in `host/policy.py` rather than `host/windows_tools.py`,
   because the decision belongs to the policy engine.
4. T10's gate registration cannot be done without editing a protected Phase 0
   file. Decided: the Phase 0 files stay untouched and the host capability is read
   beside the Phase 0 gate, so the release procedure gains one report and loses
   nothing.
5. `close_window` needs an approval for every window, not only document windows.

## What is not done

- **E2** for I1, I2, I8, I9. The workflow exists; it has not run.
- **T9's native run** and therefore **T5-A**. The suite is written; it has not run.
- The **suspended piped spawn**. Refused with a reason rather than half-built.
- `docs/phase1-native-windows-report.md`, which by definition cannot be written
  before the native run happens.
- The release recommendation. It cannot be made honestly yet: the contract's own
  gate requires native evidence that does not exist. The honest current state is
  **NOT ACCEPTED — pending E2 and E3**, not because anything failed, but because
  the evidence the contract requires has not been produced.
