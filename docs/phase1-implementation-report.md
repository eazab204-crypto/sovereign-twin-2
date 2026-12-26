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
| T4 | `941c432`, `3fdd898` | `host/windows_refs.py`: refs as hashes of the element, staleness refused before input, refs scoped to a task; then ambiguity decided within a read, so a second read of a window keeps its references (the tenth native run's failure) | E1; the fix awaits run eleven |
| T5 | `e49d991` … `02fe755` | availability grant, host schema, guard and job controller, the eighteen containment tests, worker protocol, presence-only activity, suspended spawn | E1 |
| T5-I | `8a5a2ad`, `8468ea9`, `da1dba2` | the closed exempt set, the durable lease row, the canonical test names, and the assembly that maps all thirteen invariants to the tests that measure them | E1 |
| T6 | `e29d826` | `host/windows_tools.py`, `host/cli.py`, `host/__main__.py`: five ToolSpecs, the separate entry point, `admit()` so act and launch share one gate | E1 |
| T7 | `5b9ffce` | five verifiers, the `effect: "unknown"` shape, the baseline comparison, the pre-action screenshot | E1 |
| T8 | `e62a9ed` | `host/policy.py`: the per-call classifier on the existing approval ladder | E1 |
| T9 | `6db5317` | `host/test_app.py` and `tests/test_host_native.py`: the controlled window, the twelve scenarios, N1–N5, the kill-quarantine test | **run natively ten times on the owner's machine**; each run found a real defect in code that was green at E1; tenth run 18 passed, 1 failed |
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
4. T10's gate registration: the Phase 0 gate now carries the host capability,
   under the one authorized A17 exception recorded below.
5. `close_window` needs an approval for every window, not only document windows.


## The one A17 exception, and why it exists

On 26 December 2026 the owner authorized a single edit inside the protected
boundary. This section records it exactly, so a reviewer diffing against the
baseline finds nothing unexplained.

**His words:** "عدليه عادي زي ما الخطه بتقول" ("edit it as the plan says"),
app-chat, 11:03:10 PM EET, author `user`.

**File:** `src/sovereign_twin/acceptance/gate.py`.

**Lines added:** four, immediately after the `windows_compatibility` row in
`SPECS` — three comment lines and one `CapabilitySpec` row:

```python
        CapabilitySpec("windows_host_agent", False, PLATFORM, "the host tools run against a real Windows desktop"),
```

Nothing was modified, renamed, deleted or reformatted. `git diff` against the
baseline shows insertions and no deletions in that file.

**Why:** the plan's T10 requires the host capability to be resolvable by the
release gate. Without this row the gate raises `KeyError` on the host report,
because `_cap` looks every capability up in `SPECS`. The alternative — a host
report sitting beside the gate, never referenced by it — was the conservative
reading, and the owner overrode it explicitly rather than by implication.

**Why it is optional, not required:** the plan says the capability is "required
only once the native tests are stable". It is also the only form that does not
break Phase 0's own Windows job: a required capability that no job reports is
`INCOMPLETE`, so `windows.yml`'s release-gate step would go red on the next push
for a report it does not produce. Flipping the one boolean to `True` is the
change to make when the native suite is stable, and it needs the host report
added to that job's gate step at the same time.

**Everything else outside `src/sovereign_twin/host/` is byte-identical to the
baseline** except the two additive dependency blocks A17 already permits.

## What is not done

- **E2 from CI.** I1, I2, I8 and I9 have E2 from the owner's own Windows run
  (`92991f6`, 370 passed, 2 skipped, 18 deselected, 0 failed), which is a
  controlled Windows integration run. `.github/workflows/windows-host.yml` has
  still never executed: the workflow is written, not proven.
- **A native run with the tenth run's fix in it**, and therefore **T5-A**. The
  suite has run natively ten times and every run found a defect in code that was
  green at E1; the fix for the tenth run's failure is E1 evidence until run
  eleven happens.
- The **suspended piped spawn**. Refused with a reason rather than half-built.
- `docs/phase1-native-windows-report.md`, which is written from a native run that
  leaves the suite green. No run has yet.
- The release recommendation. It cannot be made honestly yet: the contract's own
  gate requires native evidence that does not exist. The honest current state is
  **NOT ACCEPTED — pending E2 and E3**, not because anything failed, but because
  the evidence the contract requires has not been produced.
