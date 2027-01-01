# Verification and receipts

What a workflow run checks before it calls itself done, and what it leaves behind.

Status: describes the code as of `8286bdc`, which changed product code and tests and reached main
at `70b1bb4`. The tests that pin it are in `tests/test_workflow_verification.py`.

## Why this document exists

The first Phase 0-2 capability smoke test, run on the owner's Windows 10 machine on 2027-01-01,
put ten tasks through the runtime and every one of them came back failed and unverified, including
the ones that had plainly done their work. Two defects were responsible, both in this layer:

- `WorkflowNodes.verify` called `verify_task` for every task bound to a workspace without
  `diff_text` or `diff_digest`, so `diff_digest` was false by construction, and
  `tests_pass_on_rerun` was false for anything that was not a test run. A correct run could not
  pass verification.
- No receipt was issued by a workflow run at all: `ReceiptService.issue` was called only from the
  acceptance scenario.

Both were fixed at `8286bdc`, merged into main at `70b1bb4`. The same ten tasks then ran again on
the same machine and returned ten of ten PASS, with every execution test recording
`twin_runs_verified` true and seventeen receipts verifying.

## Verification is bound to the diff the task produced

`WorkflowNodes.plan` takes a manifest of the workspace before anything runs:
`scan_workspace` records each file's relative path, size and modification time, skipping build and
tool state (`.git`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.tox`, `.venv`,
`node_modules` and similar). That baseline travels in the run state.

At verification the workspace is scanned again, the two manifests are compared
(`manifest_difference`), and the difference is rendered as deterministic text
(`manifest_diff_text`) whose SHA-256 is the diff digest. Both the text and the digest are passed
to `verify_task`, so the check that compares them is comparing a digest of a difference that
really exists.

Three outcomes follow from that, and each is a named check in the record:

- **A task that claims changes** is verified against the difference: the claimed paths must be
  inside the workspace, the diff digest must match, and nothing staged may be unclaimed.
- **A change nobody claimed fails the run.** `no_unclaimed_changes` names the paths. A program
  that writes a file through `software.command_run` is the ordinary case: the tool records no
  change set entry for it, and the manifest difference catches it.
- **A task that claims nothing and changed nothing** is verified as a read-only task:
  `verify_read_only` checks that nothing changed outside its claims and that every artifact it
  names still verifies in the store. It is not waved through, and it is not failed by a check
  written for file changes.

## The test check applies only when there were tests

`verify_task` gained `require_tests`, defaulting to `True` so every existing caller keeps the old
rule. The workflow passes `True` only when the run produced a test verdict. When it did not, the
check is recorded as `{"applicable": false, "reason": "this task ran no tests, so it makes no claim
about them"}` rather than failing a task that never claimed to run tests, or silently reporting a
pass.

## One receipt per run

`WorkflowNodes.finalize` issues exactly one receipt per run through `ReceiptService.issue`, with
the same binding the acceptance scenario uses: the event ids of that task, the first and last
sequence numbers, and the ledger's chain head at the moment it was issued. `ReceiptService.verify`
re-reads the chain, so a receipt is evidence only while the ledger behind it still verifies. The
receipt id is written into the run's report and into the `workflow.finished` event.

## What this does not do

- **It is not a second verifier authority.** `verify_task` remains the only verifier. No check was
  removed or relaxed; the read-only path checks a smaller, correct set of claims rather than the
  same set with some checks disabled.
- **The diff is a manifest difference, not a patch.** It records which paths were added, modified
  or deleted, with size and modification time on each side, and proves the record was not altered
  afterwards. It does not show line-level content, so it does not replace a review of a change.
- **A receipt is not a proof of correctness.** It binds one run's events and the chain head; what
  the run did is what the verification checks above it established.
- **Verification runs per step; the receipt is per run.** A run of four steps records four
  verification results and one receipt.
