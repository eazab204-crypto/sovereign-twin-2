# Phase 2, implementation report

What was built, on which commit, and why each decision was made. The evidence
for every claim here is in `phase2-test-evidence.md`; the limits are in
`phase2-known-limitations.md`.

## Where the work lives

Branch `phase2`, one commit per package on top of `a2c5136`. Nothing is merged
to `main` and no other branch was touched.

| Commit | What it adds |
|---|---|
| `7fc7322` | WP-1: the workspace model, trust, commit-scoped grants, path containment |
| `06b9753` | the WP-1 evidence record |
| `9140423` | WP-2: file_list, file_read, file_meta, file_search |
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
| `a2679c8` | WP-11: the governed engine bridge |
| `c99fb30` | WP-13: the acceptance harness |

## The shape of it

One runtime, one policy engine, one tool boundary. Everything Phase 2 adds is a
registered tool behind the kernel's executor, so policy, approvals, the
operation record, verification and receipts apply without a second path:

```
goal → workflow → policy (with argument inspection) → approval → executor
     → tool handler → verification → receipt → task state
```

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

## What is not done

WP-12 (repository map) was not built: it is optional, and the file tree plus
search is the approved fallback. Everything else is in
`phase2-known-limitations.md`.
