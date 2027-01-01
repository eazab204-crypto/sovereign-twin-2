# Phase 2, implementation report

What was built, on which commit, and why each decision was made. The evidence
for every claim here is in `phase2-test-evidence.md`; the limits are in
`phase2-known-limitations.md`.

Product code and tests last changed at `fb1b67b`, `bb559d3` and `8286bdc` - the
command-duration clock, the host responsiveness probe, and verification bound to a
task's diff with one receipt per run - merged into main at `1cdb9c0`, `ef95e5e` and
`70b1bb4`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document
does not go stale when one lands (`documentation-conventions.md`).

## Where the work lives

Branch `phase2`, one commit per package on top of `a2c5136`. Nothing is merged
to `main` and no other branch was touched.

| Commit | What it adds |
|---|---|
| `7fc7322` | WP-1: the workspace model, trust, commit-scoped grants, path containment |
| `06b9753` | the WP-1 evidence record |
| `9140423` | WP-2: file_list, file_read, file_meta, file_search |
| `97fbf94` | CI: the Phase 2 suites run on Windows for every push to `phase2` |
| `f78e40d` | WP-3: file_write, file_edit, file_patch, atomic writes |
| `66c2c10` | WP-4: file_delete, file_read_sensitive, both approval-gated |
| `22abe44` | WP-5: command_run, allowlist, deadline, containment, capture |
| `074cba7` | CI: the Phase 2 Windows job |
| `06cf133` | CI: two Windows pools |
| `a7a37d5` | Job Object containment owner, cancellation, WP-6 argument policy |
| `4053872` | WP-7: git_status, git_diff, git_log, git_branch |
| `c6c74bd` | WP-8: branch, switch, stage, commit, owner-work protection |
| `d7af8b7` | WP-9: test_run and the five-outcome taxonomy |
| `1344f88` | git apply with index semantics |
| `03df417` | WP-10: independent verification |
| `a2679c8` | WP-11: the governed engine bridge (the first version; closed against a real engine at `feecb97`, see below) |
| `c99fb30` | WP-13: the acceptance harness |

The phase then closed its documents and went to the owner's machine, which found
what Linux could not. Those commits, in order:

| Commit | What it adds |
|---|---|
| `d2b08f2` | WP-14: the four Phase 2 closing documents |
| `c5414fb` | repairs from the first native Windows run: bytes to git, UTF-8 from children |
| `92ba8da` | the evidence record for that repair |
| `bba80c1` | the job controller opens the handle it assigns |
| `878bb7a` | the evidence record at `bba80c1` |
| `97b87a4` | a run must import the checkout it collected from |
| `abab740` | a terminated job is not finished with `taskkill` |
| `2caacf1` | the evidence record at `abab740`: the run that made Windows green |
| `3efeced` | child output is UTF-8 everywhere, never the ANSI code page |
| `bd855cb` | the native Windows run recorded as E3 evidence, and the limits it settles |
| `7735642` | the acceptance document records the Windows evidence as closed |
| `45d2ec7` | the acceptance matrix, and the four gaps it exposed |
| `0997f91` | the evidence record at `45d2ec7` |
| `5d2dd4d` | the `taskkill` fallback is forced and proven, not assumed |
| `4490989` | a repository without a git identity says what to set |
| `9541263` | the launch-job test identifies its own child, and proves the isolation |
| `2071b6f` | a job lists members, so the isolation test asks about live strangers |
| `237f706` | the evidence the last three runs produced, recorded |
| `ad83a6c` | a probe for the launched app that opens no window |
| `8244e05` | a launched window may belong to a child, and a lost keystroke is not success |
| `1fd0597` | read the value not the label, bring the window forward, keep the job reachable |
| `593e37b` | the keypress test says what the field held when OK was pressed |
| `b39997c` | a select-all that selected nothing is not a success |
| `c4b981e` | click, invoke and focus refuse what could not have worked |
| `69fc297` | the foreground check answers only where it can |
| `feecb97` | WP-11 against a real engine: the engine reaches the kernel's tools and nothing else |
| `ec3a333` | the engine's base URL leaves the Phase 0 settings |
| `d1541b8` | the provider chain: Gemini, Groq, OpenRouter, local, with six failure classes |
| `1cd73ed` | WP-12: the repository map |
| `d1a758f`, `94d8dd5` | the pinned tool lists gain `software.repo_map`, deliberately |
| `7839afc` | the first real provider calls, recorded |
| `082baa2` | Groq called for real, and the defect that stopped the engine there |
| `17c6660` | the `prompt_cache_key` guard, so the engine runs on Groq |
| `3fb41ca` | the engine on OpenRouter, measured |
| `4321ea9` | the three external review findings: git parsed rather than read at `argv[1]`, git paths read NUL-separated, and a survivor sweep whose unknown is no longer a pass |
| `cda8fa2` | two defects in the new path tests that the Windows pools found, no product change |
| `fb1b67b` | the command duration measured on a clock that resolves on Windows (`time.perf_counter`), merged at `1cdb9c0` |
| `bb559d3` | the host responsiveness probe asks Windows whether the window is hung instead of treating a missed budget as one, merged at `ef95e5e` |

Product code and tests last changed at `fb1b67b` and `bb559d3` - the command-duration
clock and the host responsiveness probe, merged into main at `1cdb9c0` and
`ef95e5e`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only. `3fb41ca`
records the OpenRouter engine measurement and is older than both remediations. The branch is built on `a2c5136`. The number of
commits is not stated here on purpose: it moves with every documentation commit,
while the base and those two commits do not.

## The shape of it

One runtime, one policy engine, one tool boundary. Everything Phase 2 adds is a
registered tool behind the kernel's executor, so policy, approvals, the
operation record, verification and receipts apply without a second path:

```
goal → workflow → policy (with argument inspection) → approval → executor
     → tool handler → verification → task state
     → one receipt for the whole run, issued at finalize
```

The receipt is issued once per run, at `finalize` (`8286bdc`, merged at
`70b1bb4`); before that a workflow run issued none, and only the acceptance
scenario did. What verification checks, and what it does not, is
`verification-and-receipts.md`.

Three decisions carry most of the weight.

**The workspace decides what may be touched.** `WorkspaceService.resolve()` is
the only path validator: it checks the path as written (reparse points, device
names, alternate data streams, trailing dots and spaces), then lexically with
`..` collapsed, then the resolved path again. A tool that resolves a path itself
would be a bug in that tool, not a second policy.

**Trust is the owner's, and code execution is commit-scoped.** A workspace is
untrusted until the owner says otherwise. Code execution needs a trusted
workspace or a grant naming the current commit, and the grant is compared with
the live HEAD on every check, so it lapses when the head moves with no
background job to run.

**The task's own change set is the only thing a commit may carry.** Every write
records its path in the ledger. Staging refuses a path outside it; committing
refuses when anything staged is outside it. The owner's work cannot be swept
into a task's commit by accident, and that is tested with the owner's file
staged before the task starts.

## Reuse

| Reused | For |
|---|---|
| the existing executor, policy, approvals, operations, ledger, artifacts | every tool in the package |
| the host Job Object controller | command containment on Windows |
| git CLI in argv form | every git tool |
| ripgrep, when installed | content search, with a Python walk behind it |
| JUnit XML from pytest | the test verdict |

One dependency was added to the base set after the first native Windows run:
`pywin32==312; sys_platform == 'win32'`. It was already in the `host` extra, but
`software.command_run` promises a Job Object on Windows, so the package that
provides it belongs in the base install rather than in an extra an owner may
never ask for. Nothing from Aider, mini-SWE-agent or SWE-ReX was introduced.

## Deviations from Revision 3b

1. Workspace settings are their own object (`software/config.py`) rather than
   new fields on the Phase 0 `Settings`, because a test pins the Phase 0 field
   list and Phase 1 already keeps its settings separate.
2. Search reuses ripgrep or a Python walk rather than the OpenHands SDK's grep,
   because the SDK is an optional extra that would have become a hard
   dependency.
3. `file_patch` is a strict applier written here; the WP-0 S-c spike script is
   not in the repository and its copy was lost, so it could not be reused
   verbatim. `git apply` then covers index semantics.
4. The argument classifier and the shell tool landed in the same commit as the
   Job Object and cancellation work, because they touch the same files and the
   suite only passes with both.
5. `git apply` was delivered as its own commit after WP-9, as instructed.

## WP-11, closed against a real engine

The bridge existed from `a2679c8`, and the backend did not use it: it started an
OpenHands conversation with the SDK's default tool set, a real terminal and a real
file editor, working directly on the directory. The governed path was tested
against a stub and the ungoverned path was what the registered tool called.

That is closed. `software/openhands_tools.py` offers the kernel's own tools to the
engine, `run_bounded_task` requires the bridge and starts the conversation with
`include_default_tools=[]`, and a run without a bridge is refused. The engine's
actions land on kernel tools or nowhere. `native_tools.ENGINE_TOOLS` names the
surface an engine run may reach: read, edit, git-read and test.

A real SDK conversation was run to prove it, with a scripted model endpoint so no
provider is paid. `phase2-wp-11-engine-evidence.md` is the record.

## What is not done

WP-12 (the repository map) is built: `software/repo_map` ranks the files the rest
of the code refers to most, lists their definitions and cuts the map to a token
budget, with a plain-tree fallback. `phase2-wp-12-repomap.md` is its record.
Everything else is in `phase2-known-limitations.md`.
