# Phase 2, round 2: the Windows evidence and what it found

This section covers the second half of the phase: the first native Windows runs,
the defects they exposed, the repairs, and the evidence those runs now carry. It
was written after the branch was green on three surfaces and is the record of how
it got there, including the mistakes made on the way.

## The runs, in order

| Run | Where | Commit | Result |
|---|---|---|---|
| 1 | owner's laptop, full suite | `d2b08f2` | 14 failed, 793 passed, 39 skipped, 345s |
| 2 | owner's laptop, full suite | `97b87a4` | 1 failed, 816 passed, 40 skipped, 336s |
| 3 | owner's laptop, full suite | `2caacf1` | 821 passed, 40 skipped, 0 failed, 343s |
| 4 | GitHub CI, windows-2022 and windows-2025 | `9541263`, `2071b6f` | 841 passed, 42 skipped, 0 failed on each pool |
| 4b | GitHub CI, windows-2022 and windows-2025 | `69fc297` | 858 passed, 43 skipped, 0 failed on each pool; work-package step 260 passed, 1 skipped, 640 deselected |
| 4c | GitHub CI, windows-2022 and windows-2025, the head that carries these documents | `4641804`, `5305d54` | 858 passed, 43 skipped, 0 failed on each pool; work-package step 260 passed, 1 skipped, 640 deselected. Both commits change documentation only |
| 5 | owner's laptop, native UI suite | `1fd0597` | 1 failed, 34 passed, 4 skipped |
| 6 | owner's laptop, native UI suite | `b39997c` | 35 passed, 4 skipped, 0 failed |
| 7 | owner's laptop, the four manual tests | `c4b981e` | all four passed: the elevated test at `2071b6f`, `reports_real_input`, `lock_and_unlock` and `video_or_reading` at `c4b981e` |

## The defects the Windows runs found

Each one is stated with the commit that carried it, because the difference
between a defect the phase introduced and a defect it merely inherited matters to
the reader.

| Defect | Introduced by | Repaired at |
|---|---|---|
| `software.command_run` never had a Job Object: the controller refused a pid-only assignment and the refusal was swallowed, so every Windows command fell back to `taskkill /T` while the result claimed containment | Phase 2, `22abe44` (WP-5 added the caller) | `c5414fb`, corrected at `bba80c1` |
| Text handed to `git apply` and `git check-ignore` was translated to CRLF on the way into the pipe, so a patch did not apply to an untouched file and every ignore rule failed | Phase 2, `4053872` and `c6c74bd` | `c5414fb` |
| Child output was decoded with the Windows ANSI code page, so a UTF-8 hit, diff or path killed subprocess's reader thread and took the output with it | Phase 1 code, first exercised on a machine with Arabic paths | `3efeced` |
| A fixture assumed a global git identity, which a fresh CI runner does not have | Phase 2, `c6c74bd` (test) | `4490989` |
| The launch loop matched only the launched pid, so a window owned by a process that pid had spawned was never found and the launch timed out after 20 s | Phase 1, present at `a2c5136` | `8244e05` |
| `type_text` and `key` reported success without reading anything back, so a lost keystroke was a silent false receipt | Phase 1, present at `a2c5136` | `8244e05`, `1fd0597` |
| A select-all shortcut that selected nothing was reported as success and the replacement was appended instead of replacing | Phase 1, present at `a2c5136` | `b39997c` |
| `click`, `invoke` and `focus` dispatched without checking anything | Phase 1, present at `a2c5136` | `c4b981e` |

## The two regressions this round introduced, and fixed within the hour

Both were mine, both at `8244e05`, and both were caught by the next native run
rather than by review:

1. **The read-back read the label, not the value.** On a UIA edit, `window_text()`
   is the control's Name, which is the label beside the field, so a text that had
   landed looked like a text that never arrived, and two tests that had been
   passing were refused. Fixed at `1fd0597` by reading the value first.
2. **The launch job was recorded only under the launched pid.** When the window
   belongs to a child, the caller looks the job up by the window's pid, found
   nothing, and the launch looked uncontained although the job had been assigned
   and verified. Fixed at `1fd0597` by recording it under both pids.

A third, found by CI rather than by the owner: the new foreground check refused
on a runner, because a runner has no foreground window at all. Fixed at `69fc297`
by answering the question only where it can be answered.

## What the manual tests require, and what they showed

The four tests that need a person at the keyboard are skipped unless
`--run-native-manual` is passed, and each one prints its instruction.

| Test | What the owner does | What proves it |
|---|---|---|
| `test_win32_reports_real_input` | presses a key or moves the mouse once | the observer reports the input within 60 s and the event is newer than the start |
| `test_win32_detects_lock_and_unlock` | presses Win+L, waits, unlocks | the session probe says "not locked", then "locked", then "not locked" again |
| `test_win32_does_not_treat_video_or_reading_as_input` | plays a video and touches nothing for two minutes | no input event is recorded in that window |
| `test_an_elevated_target_is_refused_natively` | opens Notepad as administrator and leaves it open, from a normal shell | the host refuses to act on a window above it and names both integrity levels |

Results on the owner's machine: all four passed. The elevated test passed at
`2071b6f` (1 passed, 1.71 s). `reports_real_input`, `lock_and_unlock` and
`video_or_reading` passed at `c4b981e`. That is every test in the suite that needs
a person at the keyboard, green on the machine the product will run on. They were
run once more at `cda8fa2`, the last commit of that round, and all four passed again.

## What this round changed about the claim

Before it, the Windows claims rested on unit tests against fakes. After it, the
Job Object, the deadline path, the `taskkill` fallback, the integrity boundary,
the native UI suite and the four tests that need a person at the keyboard have all
run on Windows at E2 or better, and the suite is green on the owner's machine and
on both CI pools at `69fc297`, the last commit of this round. The two commits
after it (`4641804` and `5305d54`) change documentation only and were green on
both pools with the same counts. The one thing the phase still does not claim is
network isolation, which was never claimed and is reported as `unknown`.

## After this round: the engine, the map and the chain

| Commit | What it did |
|---|---|
| `feecb97` | WP-11 against a real engine, and the hole it exposed: the engine now reaches the kernel's tools and nothing else |
| `ec3a333` | the engine's base URL left the Phase 0 settings, after a pinned test caught it |
| `d1541b8` | the provider chain: Gemini, Groq, OpenRouter, local, six failure classes read from structure |
| `1cd73ed` | WP-12, the repository map |
| `d1a758f`, `94d8dd5` | two tool-list pins gained `software.repo_map`, deliberately |
| `7839afc` | the first real provider calls, recorded |
| `082baa2` | Groq called for real, and the `prompt_cache_key` defect that stopped the engine there |
| `17c6660` | the guard that strips `prompt_cache_key` for providers that reject it, so the engine runs on Groq |
| `3fb41ca` | the engine on OpenRouter, measured |

This document names `69fc297` as the last commit of this round. The commits
between `69fc297` and `17c6660` carry the work of this round: the engine wiring,
the `prompt_cache_key` guard, the repository map, the provider chain and the real
provider calls. `3fb41ca`, after it, records the OpenRouter measurement and is
documentation only. Product code and tests last changed at `fb1b67b`,
`bb559d3` and `8286bdc` - the command-duration clock, the host responsiveness
probe, and verification bound to a task's diff with one receipt per run - merged
into main at `1cdb9c0`, `ef95e5e` and `70b1bb4`; the browser surface and the Windows host tools
moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at
`ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only. The three findings of the external review were closed at
`4321ea9`, and `cda8fa2` repaired two defects in the tests those findings added
(`phase2-final-remediation-report.md`); the two remediations after them are
recorded there too. The rule that keeps these documents from going stale is in
`documentation-conventions.md`.
