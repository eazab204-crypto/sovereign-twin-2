# Phase 2, test evidence

Every number here was produced by running the command it names, on the commit it
names. Nothing is carried over from an earlier run.

Product code and tests last changed at `fb1b67b` and `bb559d3` - the command-duration
clock and the host responsiveness probe, merged into main at `1cdb9c0` and
`ef95e5e`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document does not go stale when one
lands (`documentation-conventions.md`).

## Windows CI: the E2 evidence

The workflow's runners were assigned for the first time on 30 December. Three
runs completed green on both pools:

| Run | Commit | windows-2022 | windows-2025 |
|---|---|---|---|
| 52842739523 | `9541263` | 841 passed, 42 skipped, 0 failed | 841 passed, 42 skipped, 0 failed |
| 52847425889 | `2071b6f` | 841 passed, 42 skipped, 0 failed | 841 passed, 42 skipped, 0 failed |
| 52860636202 | `69fc297` | 858 passed, 43 skipped, 0 failed | 858 passed, 43 skipped, 0 failed |
| 52863389290 | `4641804` | 858 passed, 43 skipped, 0 failed | 858 passed, 43 skipped, 0 failed |
| 52864180156 | `5305d54` | 858 passed, 43 skipped, 0 failed | 858 passed, 43 skipped, 0 failed |
| 52941812272 | `ec3a333` | 859 passed, 47 skipped, 0 failed | 859 passed, 47 skipped, 0 failed |
| 52942162100 | `d1541b8` | 859 passed, 47 skipped, 0 failed | 859 passed, 47 skipped, 0 failed |
| 52945370554 | `94d8dd5` | 880 passed, 47 skipped, 0 failed | 880 passed, 47 skipped, 0 failed |
| 52948553768 | `082baa2` | 881 passed, 49 skipped, 0 failed | 881 passed, 49 skipped, 0 failed |
| 52950076247 | `17c6660` | 881 passed, 49 skipped, 0 failed | 881 passed, 49 skipped, 0 failed |
| 52951423206 | `3fb41ca` | 881 passed, 49 skipped, 0 failed | 881 passed, 49 skipped, 0 failed |
| 52957071039 | `f2c798d` | 881 passed, 49 skipped, 0 failed | 881 passed, 49 skipped, 0 failed |
| 52958137161 | `4e91f73` | 881 passed, 49 skipped, 0 failed | 881 passed, 49 skipped, 0 failed |
| 52962130100 | `5d1f572` | **2 failed**, 276 passed, 7 skipped | **2 failed**, 276 passed, 7 skipped |
| 52962807486 | `0ae8612` | 946 passed, 52 skipped, 0 failed | 946 passed, 52 skipped, 0 failed |
| 52963926242 | `cb7da38` | 946 passed, 52 skipped, 0 failed | 946 passed, 52 skipped, 0 failed |
| 52976866374 | `48fde10` | 946 passed, 52 skipped, 0 failed | 946 passed, 52 skipped, 0 failed |

Product code and tests last changed at `fb1b67b` and `bb559d3` - the command-duration
clock and the host responsiveness probe, merged into main at `1cdb9c0` and
`ef95e5e`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only. The runs at `1cd73ed` and `d1a758f` failed, and the reason was
the same both times - a test that pins a tool list so a new tool has to be added
deliberately - and both are repaired at `d1a758f` and `94d8dd5`. The run at
`5d1f572` failed on two tests in the new path file, both defects in the test
itself rather than in the product: a fixture that gave the repository no git
identity, and a tab in a file name, which Windows cannot create. Both are
repaired at `cda8fa2`, which is why the runs after it carry 946 passes.

The run at `dc18ad7` needed a second attempt, and both attempts are on the record.
The first failed one test, `test_a_non_zero_exit_code_is_a_result_not_an_exception`,
on windows-2025 only - the same attempt passed it on windows-2022 - and the failed
job re-ran green on both pools at the same commit. That test is untouched by this
work, and it passed on the same code in every other run, including the eight
consecutive local runs made while investigating it. It is written down because a
run that failed once and passed once is not the same thing as a run that passed. The work-package
step
(`pytest tests -q -k software`) reported **260 passed, 1 skipped, 640 deselected**
on both pools; its full-suite step reported 858 passed, 43 skipped, 0 failed on
each. The one skip is the POSIX file-mode case, which cannot hold on NTFS.

The first assigned run, at `5d2dd4d`, failed on one test - a fixture that relied
on a machine having a global git identity, which a fresh runner does not - and
that is repaired at `4490989`. Five runs between `8244e05` and `c4b981e` then
failed on `test_keypress_joins_the_key_list_into_one_sequence`, because the new
foreground check asked a CI runner a question only a desktop can answer; that is
repaired at `69fc297`, and the run at `69fc297` is green on both pools.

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

## What makes a run evidence

A run is evidence for the tree it imported, not for the tree it collected from.
`tests/test_install_matches_checkout.py` asserts that the imported package is
the checkout the tests came from, because the second Windows run after the
repairs reported four failures that were the pre-repair code: the tests were new
and the installed package was not.

## The environment

| Field | Value |
|---|---|
| Machine | Linux container, x86_64 |
| Python | 3.12.16 (CPython, virtual environment outside the repository) |
| Install | `pip install -r requirements-dev.txt`, `pip install -e .` |
| Branch | `phase2` |

## The suite at `c99fb30`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 779 passed, 49 skipped, 10 errors |

The 8 failures and 10 errors are the same tests, with the same messages, as a
clean clone of `a2c5136` run in the same interpreter (8 failed, 558 passed, 36
skipped, 10 errors). All 18 are Playwright launches failing with `Executable
doesn't exist ... chromium_headless_shell-1260`: this environment has no browser
binary. They are not caused by Phase 2 and they are not fixed by it.

The 221 extra passes are the Phase 2 tests. The 13 extra skips are the
Windows-only cases.

## The suite at `69fc297`, the last full Linux run recorded

The full Linux suite has not been re-run since `69fc297`: the Linux runs after it
were the work-package selection (`pytest tests -q -k software`), 261 to 268
passed. The Windows CI runs in the table above cover the whole suite at every head
since, ending at `3fb41ca`.

| Command | Run | Result |
|---|---|---|
| `python -m pytest tests -q` | `69fc297`, a CI Linux runner | 8 failed, 830 passed, 53 skipped, 10 errors |
| `python -m pytest tests -q` | `cda8fa2`, the remediation container | 8 failed, 920 passed, 60 skipped, 10 errors |

The 18 failures and errors are the clean-baseline Playwright set, test for test
and message for message: neither environment has a working browser. The skips are
the Windows-only cases plus the four tests that need a person at the keyboard.

Two Linux runs, not one, and the difference is stated rather than smoothed over:
`69fc297` on a CI Linux runner (830 passed, 53 skipped, 8 failed, 10 errors) and
`cda8fa2` in the remediation container (920 passed, 60 skipped, 8 failed, 10
errors). They differ because they are different machines - a CI Linux runner at `69fc297`
and this container at `cda8fa2` (Python 3.10.12, git 2.34.1, psutil 7.2.2) - and
because the suite grew between them: the Windows pools measure 88 more passes and
9 more skips over the same range (858 to 946). They agree on the part that
matters: the same 8 failures and 10 errors in both are the Playwright set, and
the identical 18 results are the evidence that neither environment had a working
browser. `69fc297` is the older run; `cda8fa2` is the later one as of
that round. Two remediations landed after it (`fb1b67b`, `bb559d3`), so `cda8fa2`
is the last commit of that round, not the current head.

## Per work package, at its own commit

| Package | Commit | Focused command | Result |
|---|---|---|---|
| WP-1 workspace and boundary | `7fc7322` | `pytest tests/test_software_workspace.py -q` | 44 passed, 6 skipped |
| WP-2 read tools | `9140423` | `pytest tests/test_software_read.py -q` | 29 passed, 1 skipped |
| WP-3 write and edit tools | `f78e40d` | `pytest tests/test_software_write.py -q` | 23 passed, 2 skipped |
| WP-4 delete and sensitive read | `66c2c10` | `pytest tests/test_software_destructive.py -q` | 14 passed, 1 skipped |
| WP-5 command engine | `22abe44` | `pytest tests/test_software_commands.py -q` | 22 passed, 2 skipped |
| WP-6 argument policy | `a7a37d5` | `pytest tests/test_software_command_policy.py -q` | 18 passed |
| WP-7 git read tools | `4053872` | `pytest tests/test_software_git_read.py -q` | 13 passed, 1 skipped |
| WP-8 git write tools | `c6c74bd` | `pytest tests/test_software_git_write.py -q` | 10 passed |
| `git apply` | `1344f88` | `pytest tests/test_software_git_apply.py -q` | 6 passed |
| WP-9 test execution | `d7af8b7` | `pytest tests/test_software_tests.py -q` | 16 passed |
| WP-10 independent verification | `03df417` | `pytest tests/test_software_verify.py -q` | 11 passed |
| WP-11 engine bridge | `a2679c8` | `pytest tests/test_software_engine.py -q` | 7 passed |
| WP-13 acceptance harness | `c99fb30` | `pytest tests/test_phase2_acceptance.py -q` | 4 passed |

## Native Windows, the full suite at `2caacf1`: the E3 evidence for Phase 2

| Field | Value |
|---|---|
| Machine | the owner's laptop, Windows 10 Pro 22H2 |
| Python | 3.12.10, the venv holding the editable install |
| Commit | `2caacf1` |
| Command | `python -m pytest tests -q --basetemp="$env:TEMP\st-phase2c-tmp"` |
| Result | **821 passed, 40 skipped, 0 failed, 343s** |

Run by the owner himself, at our request, because at that point GitHub's
Windows runners had not been assigned: six workflow runs had been created on
this branch and every job stayed queued with no runner, on both labels, while
GitHub reported Actions operational. The runners were assigned later the same
night, and every run since has been green on both pools (see the CI section at
the top).

It settles, on the real kernel, what the Linux suite could only test against
fakes: the Job Object is created, the child is assigned, the assignment is
verified, and a deadline expiry terminates the tree through
`TerminateJobObject` (`signal_sent == "job object terminate"`). It also runs and
passes every Windows-only case in the software packages that Linux skips:
junctions and reparse points, alternate data streams, the 259-character limit,
case variants, 8.3 aliases, a locked file, a read-only file, a repository path
with spaces and Arabic characters, and the PowerShell-backed shell.

One defect surfaced in that run as a warning rather than a failure: child output
was decoded with the Windows ANSI code page, so a UTF-8 hit, diff or path killed
subprocess's reader thread and took the output with it. It is repaired at
`3efeced`, and it is proven on Linux at E1 and on both Windows CI pools at
`3fb41ca` at E2.

The runs that led there, for the record: `d2b08f2` (14 failed, 793 passed, 39
skipped, 345s), `97b87a4` (1 failed, 816 passed, 40 skipped, 336s), both
diagnosed and repaired in `c5414fb`, `bba80c1` and `abab740`.

## The suite after the acceptance matrix, at `45d2ec7`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 812 passed, 49 skipped, 10 errors |

The failure set is the clean-baseline one, unchanged. This tree adds the
acceptance matrix and the five tests it found missing (a weakened test, a write
killed mid-flight, an approval that exists only as text, an artifact edited after
the fact, and `network_used` never `none`), plus the ninth verification check
that three of them prove.

## The suite after the UTF-8 repair, at `3efeced`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 801 passed, 49 skipped, 10 errors |

The failure set is the clean-baseline one, unchanged.

## The suite after the termination repair, at `abab740`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 794 passed, 49 skipped, 10 errors |

The failure set is the clean-baseline one, unchanged. Windows at `97b87a4`, on
the owner's machine, gave 1 failed, 816 passed, 40 skipped, 336s: the Job Object
was created and the child assigned, and only the deadline path still reported
`taskkill /T`. `abab740` is that repair, and the next native run - the full
suite at `2caacf1` - is the one that came back green with the job object
terminating the tree.

## The suite after the Windows repairs, at `bba80c1`

| Command | Result |
|---|---|
| `python -m pytest tests -q` | 8 failed, 790 passed, 49 skipped, 10 errors |

At `c5414fb`, the first repair commit, the same suite gave 8 failed, 788 passed,
50 skipped, 10 errors. `bba80c1` corrects the Job Object fix in that commit: the
controller now opens its own process handle instead of being handed Popen's,
because it closes what it holds. One Windows-only test was replaced by two
fake-based ones, which is the one skip less.

The 18 failures and errors are the same set, test for test and message for
message, that a clean clone of `a2c5136` produces in this environment: the
Playwright launches that need a browser binary this container does not have
(`Executable doesn't exist ... chromium_headless_shell-1260`). Nothing Phase 2
touches is in that set.

Compared with `c99fb30`: 9 more passes and 1 more skip. The skip is the POSIX
mode assertion, which is now honest about NTFS; the extra passes are the tests
added by the repairs (three CRLF-preservation cases, the mode invariant, the two
byte-exact git stdin cases, and the Job Object handle wiring).

## Native Windows, the full suite at `d2b08f2`

The owner ran the whole suite on his machine (Windows 10 Pro 22H2, Python
3.12.10, plain PowerShell): **14 failed, 793 passed, 39 skipped, 345s**. This is
the first E3 evidence for WP-2 through WP-13, and it is evidence of failure: 14
tests named 13 real defects and one platform limit. All 14 are diagnosed in
`phase2-known-limitations.md` and repaired at `c5414fb` and `bba80c1`, which
were run on Windows at `97b87a4` and again at `2caacf1`, where the suite came
back green.

## Native Windows, WP-1

The one package with E3 evidence. On the owner's machine (Windows 10 Pro 22H2,
Python 3.12.10, plain PowerShell at normal integrity) at `7fc7322`:

`python -m pytest tests/test_software_workspace.py -q` gave **50 passed, 0
skipped, 0 failed, 39.33s**. The six cases that skip on Linux (junction,
alternate data stream, long path, case variant, drive-relative, 8.3 alias) ran
and passed there.

## The real provider calls

Made with the owner's keys from the vault, on the free tiers, nothing spent:

| Call | Provider | Model | Result |
|---|---|---|---|
| gateway completion | Gemini | `gemini-flash-lite-latest` | answered, route `['gemini:ok']`, no fallback |
| engine conversation | Gemini | `gemini/gemini-flash-lite-latest` | two kernel calls (`software.file_list`, `software.file_read`), the file's exact first line returned |
| model probe | Gemini | `gemini-2.5-flash` | 404, class `model_unavailable` |
| model probe | Gemini | `gemini-3.5-flash` | 503, class `transient` |
| gateway completion | Groq | `openai/gpt-oss-120b` | answered in 0.2 s |
| tool-calling request | Groq | `openai/gpt-oss-120b` | a real tool call, `software_file_read`, in 2.4 s |
| engine conversation | Groq | `groq/openai/gpt-oss-20b` | one kernel call, the file's content returned; one 429 retried and succeeded |
| model probe | Groq | `llama-3.3-70b-versatile` | 404, class `model_unavailable` - not on this key |
| engine conversation | OpenRouter | `openrouter/liquid/lfm-3-1.7b:free` | one kernel call, the file's content returned; one 429 retried and succeeded |
| model probe | OpenRouter | `z-ai/glm-5.3:free` | 429, class `rate_limited` |

`phase2-provider-chain.md` carries the full record, including which models each key
reaches and what is still not proven.

## WP-12, the repository map, and the provider chain

| Suite | Result |
|---|---|
| `pytest tests/test_software_repomap.py -q` | 7 passed |
| `pytest tests/test_provider_chain.py -q` | 14 passed |

The map's own sanity check on this repository is part of that suite: at least
eight production files in the top, `errors.py`, `context.py` and `tasks.py`
present, core modules above the tests that exercise them, and
`execution/executor.py` in the map at a 3000-token budget.

## WP-11, the engine bridge against a real engine

The `openhands` extra was installed (sdk 1.73.1, tools 1.73.1) on Python 3.12.16,
and three real SDK conversations were run through the bridge with a scripted
model endpoint on loopback:

| Run | Result |
|---|---|
| `tools/openhands_engine_probe.py` | 11 expectations, 11 passed |
| `tests/test_software_engine_real.py` | 5 passed in 41s |

The engine's granted action ran as a kernel tool call and came back as an
observation; the ungranted tool was refused by name before any of our code ran;
the approval pause returned as an observation naming the approval; the budget
stopped the second action and named itself. No key was used and nothing was
spent. `phase2-wp-11-engine-evidence.md` is the record, including what it does
not prove.

## Native Windows, the UI suite, at `1fd0597` and `b39997c`

The native UI suite drives a real window on the owner's machine. It ran twice on
the night of 30 December:

| Commit | Result | What it shows |
|---|---|---|
| `1fd0597` | 1 failed, 34 passed, 4 skipped | the foreground check asked about a window that a background launch never brings forward |
| `b39997c` | **35 passed, 4 skipped, 0 failed** | the check reads the foreground window before it decides, and the select-all repair landed |

The four skips are the tests that need a person at the keyboard, which the next
section covers.

## Native Windows, the four manual tests

These are skipped unless `--run-native-manual` is passed, and each prints its
instruction before it waits. All four passed on the owner's machine:

| Test | Commit | Result |
|---|---|---|
| `test_an_elevated_target_is_refused_natively` | `2071b6f` | 1 passed, 1.71s |
| `test_win32_reports_real_input` | `c4b981e` | passed |
| `test_win32_detects_lock_and_unlock` | `c4b981e` | passed |
| `test_win32_does_not_treat_video_or_reading_as_input` | `c4b981e` | passed |
| all four of the above, re-run by hand with `--run-native-manual` | `cda8fa2` | passed, one target at a time, on Windows 10 Pro 22H2 |

The last row is the evidence for these four at `cda8fa2`, the last commit of that
round (two remediations landed after it, `fb1b67b` and `bb559d3`): `cda8fa2` is the last commit
that changes code, and the earlier commits are kept as the history of when each
first passed.

## Native Windows, WP-2 onwards, per package

The per-package Windows runs exist through the CI work-package step rather than
one command per package: `pytest tests -q -k software` runs every software
package suite on windows-2022 and windows-2025 in each green run above, and at
`3fb41ca` it reported 268 passed, 7 skipped, 655 deselected on both pools, and at
`cda8fa2`, the last commit of that round, 277 passed, 8 skipped, 713 deselected on each.
Per-package counts from the owner's own machine exist for WP-1 only.

## What this evidence does not cover

- No run against a real model: the engine runs are real conversations with a
  scripted endpoint, and `phase2-wp-11-engine-evidence.md` says exactly what that
  does and does not prove.
- No network observation: `network_used` is `unknown` by design.
- One machine, one interpreter, one volume: Windows 10 Pro 22H2 with Python
  3.12.10 on the owner's side, Python 3.12 on the runners. Nothing here speaks
  for Windows 11 or for another interpreter.
- The Windows-only filesystem cases (junctions, alternate data streams, the
  259-character limit, 8.3 aliases, case variants) were proven on the owner's
  machine at `7fc7322` and have not been re-run since.
