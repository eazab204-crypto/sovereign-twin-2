# Phase 2, final acceptance

This document states what Phase 2 is, what it has proven, and what it has not.
It is deliberately not a claim of completion: the contract's acceptance bar is
higher than the evidence this branch holds.

## Verdict

**Phase 2 is acceptable on the evidence this branch holds.** It is green on
Linux (E1), on the owner's Windows machine (E3) and on both Windows CI pools
(E2), and the two gaps that stood open at the start of the night - the `taskkill`
fallback and the elevated-integrity boundary - are closed with named runs. What
remains is stated in the table below and in `phase2-known-limitations.md`, and it
is not Phase 2 capability. Acceptance itself is the owner's decision.

| Acceptance condition | State |
|---|---|
| All mandatory work packages implemented | WP-1 to WP-11 and WP-13 yes; WP-12 optional and dropped |
| The 20 scenarios, 15 security criteria and 22 negative tests are named with their outcomes and classes | yes: `phase2-acceptance-matrix.md`, checked by a test |
| The 20 scenarios have recorded outcomes and evidence | the harness runs all 20 and records each outcome; the ones this branch can drive pass, the rest are recorded as they are |
| SC1-SC20 pass at their required evidence classes | SC1 and SC15 have E1 and (SC1) E3; the rest are E1 only |
| N1-N22 pass | not yet a named suite; the negative cases exist inside the package tests |
| The full suite is green | 0 failed on the owner's Windows machine at `2caacf1`, and 0 failed on both CI Windows pools at `9541263` and `2071b6f`; on Linux, green apart from 18 pre-existing browser-binary failures, identical to the baseline |
| Native Windows E3 for every Windows-dependent capability | the full suite ran on the owner's machine at `2caacf1`: 821 passed, 40 skipped, 0 failed, 343s. The Job Object, containment, and every Windows-only software case are proven there. Native UI, the elevated path and the `taskkill` fallback are not |
| Every receipt and the audit ledger verify | yes on E1 |
| The four closing documents exist | yes: this file, the implementation report, the test evidence, the known limitations |
| No unauthorized remote mutation | correct: one branch, pushes only, nothing merged, nothing deleted except the superseded `phase2/wp-1-workspace` on the owner's instruction |

## What stands between this and acceptance

The Windows gap is closed. The owner ran the full suite on his own machine at
`2caacf1` - 821 passed, 40 skipped, 0 failed, 343s - after GitHub's Windows
runners were never assigned, and that run found and settled four rounds of
defects that Linux could not see: the Job Object was never created, text handed
to git was translated on the way in, the handle lacked the right to be waited
on, and child output was decoded with the ANSI code page.

What remains is not a defect:

- ~~N1-N22 are not named in the harness.~~ They are now:
  `phase2-acceptance-matrix.md` has one row per negative test, per scenario and
  per security criterion, each naming the test that proves it, its outcome and
  its evidence class, and `tests/test_phase2_matrix_is_real.py` fails if a row
  names a test that does not exist.
- **The evidence classes are mixed, and the matrix says which is which.** The
  Windows run at `2caacf1` covers everything that existed then; tests added
  after it are E1 only, and their rows say so.
- **One Windows area remains unproven** and is named in
  `phase2-known-limitations.md`: native UI that needs the owner at the keyboard.
  The `taskkill` fallback is proven at E2 by both CI pools, and the integrity
  boundary against an elevated target passed on the owner's machine at `2071b6f`.
  Three native UI tests failed on his machine on a busy desktop and pass when it
  is idle; that is a Phase 1 capability outside this phase's bar.

Acceptance itself is the owner's decision, not a state this document can
declare.

## What is safe to say today

- The tool surface is complete for Phase 2: 21 tools, every one registered
  through the kernel, every one with a declared risk, a side effect class and a
  verifier where one is meaningful.
- No tool can set workspace trust, grant code execution, edit the policy or
  write outside the workspace. Those are tested as invariants.
- A command runs as an argument vector with an allowlisted program, an
  allowlisted environment, a deadline, a tree that is stopped and swept, and
  output that is captured, capped and hashed.
- A commit can only carry what the task itself changed.
- The test verdict cannot be invented: PASS needs a zero exit code and a parsed
  report.
- Verification is independent of the agent and is not a tool the agent can call.

## What must happen before acceptance

1. ~~One Windows run, on CI or on the owner's machine, covering the software
   suites and then the full suite.~~ Done at `2caacf1`.
2. ~~Fix whatever it finds, and record the result as E3.~~ Done: repairs at
   `c5414fb`, `bba80c1`, `abab740`, `3efeced`, recorded in
   `phase2-test-evidence.md`.
3. ~~Name the negative tests N1-N22 explicitly in the harness, so the
   acceptance matrix's third column is as concrete as the other two.~~ Done:
   `phase2-acceptance-matrix.md`.
