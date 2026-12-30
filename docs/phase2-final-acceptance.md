# Phase 2, final acceptance

This document states what Phase 2 is, what it has proven, and what it has not.
It is deliberately not a claim of completion: the contract's acceptance bar is
higher than the evidence this branch holds.

## Verdict

**Phase 2 is not accepted yet.** It is implemented and green on E1, and it is
short of the evidence the contract requires.

| Acceptance condition | State |
|---|---|
| All mandatory work packages implemented | WP-1 to WP-11 and WP-13 yes; WP-12 optional and dropped |
| The 20 scenarios have recorded outcomes and evidence | the harness runs all 20 and records each outcome; the ones this branch can drive pass, the rest are recorded as they are |
| SC1-SC20 pass at their required evidence classes | SC1 and SC15 have E1 and (SC1) E3; the rest are E1 only |
| N1-N22 pass | not yet a named suite; the negative cases exist inside the package tests |
| The full suite is green | green apart from 18 pre-existing browser-binary failures, identical to the baseline |
| Native Windows E3 for every Windows-dependent capability | only WP-1 |
| Every receipt and the audit ledger verify | yes on E1 |
| The four closing documents exist | yes: this file, the implementation report, the test evidence, the known limitations |
| No unauthorized remote mutation | correct: one branch, pushes only, nothing merged, nothing deleted except the superseded `phase2/wp-1-workspace` on the owner's instruction |

## The one thing standing in the way

Native Windows evidence. The CI job exists, runs on two pools, and has never
been assigned a runner. Until it runs, or the owner runs one command on his
machine, the Windows-only behaviours listed in `phase2-known-limitations.md` are
written and unit-tested against fakes but not proven against the real kernel.

That is the whole of the gap. It is not a design question and it is not a
missing feature; it is an unassigned runner.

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

1. One Windows run, on CI or on the owner's machine, covering the software
   suites and then the full suite.
2. Fix whatever it finds, and record the result as E3.
3. Name the negative tests N1-N22 explicitly in the harness, so the acceptance
   matrix's third column is as concrete as the other two.
