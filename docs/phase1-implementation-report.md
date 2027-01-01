# Phase 1 — Implementation Report

Branch `phase-0-reuse-first`, 50 commits from the Phase 0 baseline `7e924d7`.
Every commit is authored as the owner; nothing is authored as an agent.

This report says what was built, at which evidence class, and what was not built.
It is deliberately boring about claims: where a thing has not run, it says so.

## The shape of the work

```
T0 probe -> T1 settings -> T2 smoke (E3, owner) -> T3 seam -> T4 refs
      -> T5 worker/guard/availability/activity -> T5-I gate
      -> T6 five tools + entry point -> T7 verifiers -> T8 classifier
      -> T9 native suite -> T5-A (closed at E3) -> T10 CI
```

Phase 0 is untouched. The host is a package under `src/sovereign_twin/host/`
with its own entry point, its own schema directory and its own settings class.

**Added 1 January 2027:** there is a sixth host tool, `host.windows_process`
(inspect and terminate by reference), approved after this report was written, and
the six are registered by `build_runtime` on Windows at `1c84bf5`. Every "five
tools" in the Phase 1 documents is the count as it stood when they were written.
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
| T5-A | — | — | **closed: 22 of 22 native scenarios passed at E3** (19 automated, then the three keyboard ones: 2.58 s, 14.08 s, 120.15 s) |
| T10 | `fa4dbed`, and the browser step added with the native report | `.github/workflows/windows-host.yml`, `host/acceptance.py`: the Windows host job and the capability that fails when the native suite did not execute | **green on every tip it has run since the Chromium step was added**, most recently `b510e07`: 411 passed, 3 skipped, 22 deselected in the unit step, 19 passed and 3 skipped in the native step, capability `PASS`. It failed twice before that, on the missing browser binary, which is E2 for the host tests all the same: 409 passed on `windows-2022` |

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
for a report it does not produce.

**Update, 27 December: the policy is final, and the boolean stays `False`.** The
closure brief asks for capability-aware enforcement rather than a global flag, and
that is what `aggregate(..., targeted=...)` does: a release that targets the host
gets it in its required list for that decision, and a release that does not is
never blocked by its absence. The command-line form is
`python -m sovereign_twin gate --target windows_host_agent`. A targeted capability
also has to be backed by tests that ran: a PASS whose counts show nothing executed,
or a failure behind it, is not evidence. Ten tests in `tests/test_gate.py` pin both
directions, and none of the existing gate tests changed.

**Everything else outside `src/sovereign_twin/host/` is byte-identical to the
baseline** except the two additive dependency blocks A17 already permits.

## What is not done

- **A CI job with a history rather than a state.** The host job failed twice on a
  missing Playwright browser in the job itself, and has been green on every tip it
  has run since that step was added, most recently at `b2eb30b` on 27 December 2026
  (436 passed, 3 skipped, 33 deselected in the unit step; 29 passed, 4 skipped in
  the native step; capability `PASS`). The Actions page is the authority on its
  current state; this document does not count runs, and a passing job on
  `windows-2022` is not the same claim as a stable one, or as his machine.
- **The elevated-session refusal.** E1 only. The design forbids elevation and
  refuses an elevated target, and no run has recorded the elevation it happened in.
- **Four of the eight actions.** At the tip this section was written for, `keypress`,
  `set_value`, `select` and `focus` were never performed by the native suite, and
  `close_window` stopped at the approval. The capability-closure round closed all
  five: nine native tests, green at E2 (`80ce487`) and at E3 (`b2eb30b`).
- **`docs/phase1-native-windows-report.md`** is written; what it cannot say is
  anything beyond the machine and the runs it names.
- **The release recommendation** is in that report. It is an acceptance with the
  limits named, not a clean bill: nothing failed, and three gaps are open.
- **The five actions that had no native evidence.** The capability-closure round
  fixed two mapping defects and wrote nine native tests and one manual elevated
  test for them; see `docs/phase1-capability-matrix.md`. Those nine have now run:
  29 of 29 automated native tests pass on `windows-2022` at `80ce487` and on the
  owner's machine at `b2eb30b`, and the matrix marks the five VERIFIED. The elevated
  test is the one still pending, because it needs an elevated window and a person.

## Release recommendation

**Accept Phase 1 as a working Windows host agent on this evidence, with the limits
named in `docs/phase1-native-windows-report.md` §4 carried into the acceptance.**

The grounds, stated as narrowly as the evidence allows: 29 of 29 automated native
scenarios passed on the owner's Windows 10 machine at `b2eb30b`, driving a real
desktop from read to verified action, and 22 of 22 passed there at `47b341c` before
the suite grew; the whole suite is 439 passed and 33 skipped on the build machine
with nothing skipped that could have run; 436 host tests passed on Windows Server
2022 in CI; and every defect the native runs found is fixed with a test that was
red before it.

What this does not say: that the host is safe against an elevated target (E1
only, with the native refusal still pending), that the four owner scenarios have
run on the current suite, that it has ever driven an application other than the
controlled test app and Notepad, or that its CI job is stable. The job has been
green on every tip it has run since the Chromium step was added; the Actions page is
the authority on that, not this document.
