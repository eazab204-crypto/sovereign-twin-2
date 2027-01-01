# Phase 2, final acceptance

This document states what Phase 2 is, what it has proven, and what it has not.
It is deliberately not a claim of completion: the contract's acceptance bar is
higher than the evidence this branch holds.

Product code and tests last changed at `fb1b67b`, `bb559d3` and `8286bdc` - the
command-duration clock, the host responsiveness probe, and verification bound to a
task's diff with one receipt per run - merged into main at `1cdb9c0`, `ef95e5e` and
`70b1bb4`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document
does not go stale when one lands (`documentation-conventions.md`).

## Verdict

**Phase 2 is acceptable on the evidence this branch holds.** It is green on both
Windows CI pools (E2) at `cda8fa2`, the last commit of that round - 946
passed, 52 skipped, 0 failed - on Linux (E1) at the same commit apart from the documented
browser baseline, and on the owner's Windows machine (E3): the full suite at
`2caacf1`, and every native target the remediation touched at `cda8fa2`. The four gaps that stood open during
the night - the `taskkill` fallback, the elevated-integrity boundary, the native
UI suite and the four tests that need a person at the keyboard - are closed with
named runs. What remains is stated in the table below and in
`phase2-known-limitations.md`, and it is not Phase 2 capability. Acceptance
itself is the owner's decision.

| Acceptance condition | State |
|---|---|
| All mandatory work packages implemented | WP-1 to WP-13 yes. WP-12, optional in the plan, was built as well: `software.repo_map`, with its own tests and evidence record |
| The 20 scenarios, 15 security criteria and 22 negative tests are named with their outcomes and classes | yes: `phase2-acceptance-matrix.md`, checked by a test |
| The 20 scenarios have recorded outcomes and evidence | the harness runs all 20 and records each outcome; the ones this branch can drive pass, the rest are recorded as they are |
| SC1-SC15 pass at their required evidence classes | yes: every security criterion is E1 and E2 at `3fb41ca`, and all but SC10 also hold E3 at `2caacf1`; the matrix's class column says which for every row, and SC10's second test was written after that native run |
| N1-N22 pass | yes: named one row each in `phase2-acceptance-matrix.md`, each with the test that proves it, its outcome and its class, and `tests/test_phase2_matrix_is_real.py` fails if a named test does not exist |
| The full suite is green | 0 failed on the owner's Windows machine at `2caacf1`, and 0 failed on both CI Windows pools at every green run from `9541263` to `cda8fa2` (946 passed, 52 skipped, 0 failed at `cda8fa2`, the last commit of that round); on Linux, two runs that differ and say why: `69fc297`, the older one, on a CI Linux runner (830 passed, 53 skipped, 8 failed, 10 errors, the clean-baseline Playwright set, identical to `a2c5136`), and `cda8fa2`, the current one, in the remediation container (920 passed, 60 skipped, 8 failed, 10 errors). The extra 90 passes and 7 skips are the tests added between the two commits, which the Windows pools measure as 88 more passes and 9 more skips over the same range; the same 8 failures and 10 errors in both are the Playwright set |
| Native Windows E3 for every Windows-dependent capability | the full suite ran on the owner's machine at `2caacf1`: 821 passed, 40 skipped, 0 failed, 343s. The native UI suite is green at `b39997c`: 35 passed, 4 skipped. The four tests that need a person at the keyboard all passed: three at `c4b981e` and the elevated one at `2071b6f`, and all four again at `cda8fa2`, the last commit of that round, one target at a time with `--run-native-manual`. The Job Object, containment, the `taskkill` fallback, the elevated boundary and native UI are all measured on the platform they were written for |
| The engine reaches the kernel and nothing else | yes: the engine is offered the kernel's tools, `include_default_tools=[]`, and a run without a governed bridge is refused (`phase2-wp-11-engine-evidence.md`) |
| The engine runs on the cloud providers, measured | yes: Gemini, Groq and OpenRouter each completed a real engine conversation that called a kernel tool and answered with the file's content (`phase2-provider-chain.md`). The fourth entry in the chain, the local model, is configured but has no engine run: its end-to-end execution is unverified, and this document does not claim otherwise |
| The three external review findings are closed | yes: `phase2-final-remediation-report.md` - the git policy bypass, the whitespace-split paths and the survivor verification that accepted an unknown, each with its regression tests and its evidence on Linux, both Windows pools and the owner's machine. The report's decision is PASS - READY FOR OWNER ACCEPTANCE |
| Every receipt and the audit ledger verify | yes on E1 |
| The closing documents exist | yes: this file, the implementation report, the test evidence, the known limitations, and the remediation report |
| No unauthorized remote mutation | correct: one branch, pushes only, nothing merged, nothing deleted except the superseded `phase2/wp-1-workspace` on the owner's instruction |

### After the two remediations of 2026-12-31

Two fixes landed after the evidence above, so the current state is this, and it is
stated with the commit that produced it. On `ef95e5e`, the head that carries both:

| Workflow | Run | Result |
|---|---|---|
| Phase 2 branch | `53011204321` | success; 959 passed, 54 skipped on windows-2022 and on windows-2025 |
| Phase 1 Windows Host Agent | `53011201569` | success; native 37 passed, 4 skipped |
| OpenHands bounded task | `53011201584` | success |
| Phase 0 on Windows | `53011201707` | success |
| Phase 0 acceptance (Linux, with Ollama) | `53011201492` | success |
| Phase 0 release gate | `53011201430` | success |

The two fixes are `fb1b67b` (the command-duration clock, `time.perf_counter`
instead of the 15.6 ms Windows tick) and `bb559d3` (the host responsiveness probe,
`IsHungAppWindow` instead of treating a missed budget as hung). What each one
failed on, why, and what holds it closed is `phase2-final-remediation-report.md`
section E. E3 for both is established on the owner's Windows 10 machine at
`bb545e7` (section E.4): the three probe targets 3 passed with `--run-native`, and
the two clock targets 2 passed after git was put on that shell's PATH - the first
attempt errored in its own setup, not in the product.

### After the verification and receipt merge, 2027-01-01

`8286bdc` changed product code and tests after the evidence above - verification
bound to the diff a task's changes produced, and one receipt per run - and it
reached main at `70b1bb4`. The verdict and the counts above are left exactly as
they were recorded for `ef95e5e`; this note does not rewrite them. The counts for
`70b1bb4` are:

| Workflow | Run | Result |
|---|---|---|
| Phase 0 on Windows | `53152955100` | success; 967 passed, 54 skipped, 0 failed |
| Phase 0 acceptance (Linux, with Ollama) | `53152955143` | success; 959 passed, 62 skipped, 0 failed |
| Phase 1 Windows Host Agent | `53152955117` | success; 967 passed, 13 skipped, 41 deselected, and the native suite 37 passed, 4 skipped |
| Phase 0 release gate | `53152955073` | success |
| OpenHands bounded task | `53152955171` | success |

What changed and why is `verification-and-receipts.md`.

## What stands between this and acceptance

The Windows gap is closed. The owner ran the full suite on his own machine at
`2caacf1` - 821 passed, 40 skipped, 0 failed, 343s - after GitHub's Windows
runners had stayed queued for the first six pushes, and that run found and
settled four rounds of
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
- ~~One Windows area remains unproven: native UI that needs the owner at the
  keyboard.~~ It is proven now. The native UI suite is green on his machine at
  `b39997c` (35 passed, 4 skipped), and the four tests that need a person at the
  keyboard all passed: `reports_real_input`, `lock_and_unlock` and
  `video_or_reading` at `c4b981e`, and the elevated refusal at `2071b6f` - and
  all four again at `cda8fa2`, the last commit of that round, with the manual
  step each one asks for done by hand. The
  failures in his earlier runs were real defects in how the product read a
  window, not desktop noise, and they are repaired.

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
4. ~~Run the native UI suite and the tests that need a person at the keyboard on
   the owner's machine.~~ Done: 35 passed, 4 skipped at `b39997c`, and all four
   manual tests passed, three at `c4b981e` and the elevated one at `2071b6f`, then
   all four again at `cda8fa2`.
5. ~~Make CI green at the commit that carries the code.~~ Done at every head. The last run on
   the tree as of `cda8fa2`, `52963926242` at `cb7da38` (documentation only since),
   reports 946 passed, 52 skipped, 0 failed on both pools. The run at `3fb41ca`,
   `52951423206`, reported 881 passed, 49 skipped, 0 failed, and the earlier
   `52860636202` at `69fc297` reported 858 passed, 43 skipped, 0 failed.
