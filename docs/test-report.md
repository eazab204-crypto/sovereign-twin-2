# Test report

Every number below comes from a run on 25 December 2026. Nothing in this report
is an estimate.

## Environment

| Item | Value |
|---|---|
| Python | CPython 3.10.12 (build container) |
| Target Python | 3.12.x on Windows 10 (see the limitation below) |
| SQLite | 3.37.2 |
| pydantic | 2.14.4 |
| pytest | 9.2.0 |
| Platform | Linux container, 2 vCPU |
| Windows CI | `windows-2022`, Python 3.12.10, SQLite 3.49.1, git 2.56.1.windows.2 |

**Windows is measured, not asserted.** The suite and the acceptance scenario run
on a real Windows runner in GitHub Actions on every push to this branch. The first
Windows run of this branch failed before starting any job because the workflow
YAML was invalid (a shell heredoc inside a PowerShell block scalar); the workflow
was fixed and the next run is green.

| Windows run | Result |
|---|---|
| Run URL | https://github.com/eazab204-crypto/sovereign-twin-2/actions/runs/51772526483 |
| Job | `Phase 0 on Windows`, conclusion **success**, 9 of 9 steps success, 30 s wall clock |
| Test counts printed by the runner | `tests=145 failures=0 errors=0 skipped=0 time=7.306s` |
| Acceptance scenario | exit 0; both child processes exit code 9; `side_effects_on_disk` 1 for each; 1 `reconciled_succeeded`, 1 `manual_review`; `"detected": true` at `first_divergence_seq` 3; receipt `digest_verifies` true; final task status `done`; replay matches the projection |

What CI does not cover: the owner's own laptop (different Python install, antivirus,
disk). That is the only remaining unmeasured surface.

## Commands

```
$ python -m pytest tests -q --junit-xml=results.xml
145 passed in 5.25s

$ python -m st.runtime.demo --db acceptance.db
{ ...evidence JSON... }        exit code 0
```

## Counts

| File | Tests | What it covers |
|---|---|---|
| `test_contracts.py` | 25 | every contract, validation, immutability, lifecycle table, approvals, status/body consistency |
| `test_schema_validation.py` | 15 | JSON Schema subset, argument validation, registry conflicts, MCP boundary, payload migration |
| `test_events.py` | 14 | envelope creation, canonical hashing, timezone consistency, secret refusal, round trip |
| `test_hash_chain.py` | 6 | link construction, head, filtering, project-scoped verification |
| `test_tampering.py` | 6 | UPDATE/DELETE refusal, modified/deleted/reordered detection, full-rewrite limitation, checkpoint catch |
| `test_idempotency.py` | 7 | key stability, key inputs, deduplication, retry after transient failure, permanent failure |
| `test_crash_recovery.py` | 8 | real child-process crash, all reconciliation branches, repeatability, in-flight refusal |
| `test_sqlite_transactions.py` | 9 | WAL, commit persistence, rollback, savepoints, foreign keys, backup and restore, integrity |
| `test_migrations.py` | 7 | forward, idempotent, checksums, rollback on a copy, newer-database refusal |
| `test_concurrency.py` | 2 | 72 parallel appends produce one gapless chain; four threads, one side effect |
| `test_security_default_deny.py` | 17 | unknown tools, allowlists, permission ladder, approvals, taint, MCP, self-declared approval |
| `test_replay.py` | 5 | replay equals projection, drift detected, inconsistent history refused |
| `test_logging_redaction.py` | 6 | redaction of keys and values, log lines, receipt outputs, ledger payloads |
| `test_windows_compat.py` | 9 | static scans for POSIX-only imports, fork, absolute paths, encodings, line endings |
| `test_e2e_foundation.py` | 9 | the brief's acceptance scenario, asserted end to end |
| **Total** | **145** | **0 failed, 0 skipped, 0 errors** |

## Tests verify behaviour, not that classes instantiate

Examples of the assertions that would fail if the behaviour regressed:

- `test_repeating_an_operation_does_not_run_the_tool_again` counts lines a
  handler wrote to disk and asserts exactly one.
- `test_irreversible_operation_requires_manual_review_and_is_not_repeated` kills a
  real child process and asserts the side-effect file still has one line after
  recovery.
- `test_verifier_confirmation_prevents_a_second_execution` asserts the handler was
  not called again when an external verifier says the effect landed.
- `test_modified_payload_is_detected_at_the_right_event` edits a row after
  dropping the trigger and asserts the first divergence is that exact sequence.
- `test_rewritten_chain_passes_hash_verification` proves the chain alone cannot
  stop a full rewrite, and that the checkpoint catches it.
- `test_concurrent_duplicate_operations_run_the_tool_once` runs four threads and
  asserts one side effect and one attempt.
- `test_replay_reconstructs_the_task_exactly` compares canonical JSON of the
  replayed task with the stored projection, byte for byte.

## The end-to-end scenario

`python -m st.runtime.demo` performs the scenario the brief requires and prints:

| Step | Observed |
|---|---|
| Project and task created | status `queued` |
| Lifecycle events | `queued -> running -> waiting_approval -> running -> done`, one event per transition |
| Logical operation executed | status `ok`, receipt issued, key recorded |
| Same operation retried | `skipped_duplicate`, key identical, handler not called again |
| Spend attempted with untrusted input | `denied`, approval request created, handler not called |
| After owner approval | `ok`, exactly one transfer |
| Child process killed mid-operation (verifiable tool) | exit code 9, one side effect on disk |
| Child process killed mid-operation (unverifiable tool) | exit code 9, one side effect on disk |
| Restart and reconcile | 2 scanned, 1 reconciled as already executed, 1 to manual review, no side effect repeated |
| Chain verification | `ok`, 38 events checked, head recorded |
| Receipt | digest verifies, chain ok, 2 operations, 39 events |
| Tampering | detected at sequence 3, reason `modified`, checkpoint no longer matches |
| Final state | task `done`, replay matches projection, review queue shows the unverifiable transfer |

Sample run values (they change per run because identifiers are unique):
head hash `sha256:0319fae2...e675d`, receipt digest `sha256:698f2c58...54810`.

## Defects found while building this milestone

These were found by the tests and the demo, and fixed before the final run. They
are listed because a test report that only shows green is not evidence of
anything.

1. **Operation row identity.** The operation row was created with a fresh id
   instead of the request's logical operation id, so a retry created a second
   operation and recovery could not re-derive the idempotency key. Caught by the
   first smoke run: a retry returned `ok` instead of `skipped_duplicate`.
2. **Creation race.** The operation row and the first attempt row were written in
   separate transactions. A second caller could see a fresh operation with no
   attempt and start a duplicate side effect. Fixed by making creation and the
   first attempt one transaction; caught while writing the concurrency test.
3. **Recovery overreach.** A caller that found an `in_flight` operation marked it
   `needs_reconciliation` itself, which would have converted an ordinary
   concurrent call into a fake crash. Now only the startup scan may reinterpret
   that state.
4. **Payload migration shape.** The v0 migrator assumed a flat task payload and
   ignored the `{ "task": ... }` wrapper the ledger actually stores. Caught by
   `test_legacy_task_payload_is_migrated_forward`.
5. **Recovery repeatability.** A second `recover()` re-scanned operations already
   under manual review. Now only unreviewed in-flight operations are scanned, and
   outstanding reviews are still reported.
6. **Approval on a queued task.** A task that needed approval before it had
   started stayed `queued` instead of moving to `waiting_approval`. Caught by the
   full-mode approval test.
7. **Static scan false positive.** The "every text file is opened with an
   encoding" check flagged `Kernel.open()`. The checker now distinguishes a file
   open from a class factory.

## What is not covered

- Execution on Windows or on Python 3.12 (see the limitation at the top).
- Two kernel processes writing concurrently to the same database. The crash tests
  do open a second process, but not in a write race.
- A real sandbox, a real MCP server, a real browser, a real provider. None exist
  in this milestone, so none can be tested.
- Long-running soak tests, memory growth and file-handle leaks.
