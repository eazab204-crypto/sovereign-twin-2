# Phase 2, acceptance matrix

One table per set, one row per requirement, and the test that proves each row
named exactly as the suite names it. A row is only as good as the test behind it:
`tests/test_phase2_matrix_is_real.py` parses this file and fails if a test named
here does not exist, if an id appears twice, or if an id from a set is missing.

Product code and tests last changed at `fb1b67b`, `bb559d3` and `8286bdc` - the
command-duration clock, the host responsiveness probe, and verification bound to a
task's diff with one receipt per run - merged into main at `1cdb9c0`, `ef95e5e` and
`70b1bb4`; the browser surface and the Windows host tools moved into the runtime at `8fe4926` and `1c84bf5`, with the CI corrections at `ea1e963` and `19a0ed5`; every commit after `19a0ed5` changes documentation only, so this document
does not go stale when one lands (`documentation-conventions.md`).

## Evidence classes

| Class | Meaning |
|---|---|
| **E1** | run in this container at the commit named below, with fakes where a real component is unavailable |
| **E2** | Windows CI, or a controlled Windows integration run |
| **E3** | the owner's machine: Windows 10 Pro 22H2, Python 3.12.10, real repositories |

These runs are the evidence:

- **E1**: `python -m pytest tests -q` on Linux. Two runs, and the difference
  between them is stated in full under "The Linux runs" below: `69fc297` (older):
  830 passed, 53 skipped, 8 failed, 10 errors; `cda8fa2` (current): 920 passed, 60
  skipped, 8 failed, 10 errors. The 18 failures and errors are the clean-baseline
  Playwright set in both.
- **E2**: the Windows CI runs. At `cda8fa2`, the last commit of that round
  (run `52963926242`, at the documentation-only `cb7da38`): **946 passed, 52 skipped, 0 failed**
  on windows-2022 and on windows-2025, work-package step 277 passed, 8 skipped,
  713 deselected on each. At `3fb41ca` (run `52951423206`): 881 passed, 49
  skipped, 0 failed. Every run between `9541263` and `69fc297` was green on both
  pools too; `phase2-test-evidence.md` names each, including the two that failed
  and why.
- **E3**: the owner's machine. The full suite at `2caacf1`: **821 passed, 40
  skipped, 0 failed, 343s**. The four manual tests: three at `c4b981e` and the
  elevated one at `2071b6f`, and all four again at `cda8fa2`, the last commit of that round, one target at a time.

**The Linux runs.** Two Linux runs, not one, and the difference is stated rather than smoothed over:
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

The native UI suite is green at `b39997c`: **35 passed, 4 skipped, 0 failed**.

The per-row column records the class each row actually holds. Every row whose
test is in the suite holds E2 as of `cda8fa2`, and the column says so. The rows
marked "written after `2caacf1`" hold E1 and E2 without E3: no native run has
covered them since they were written. The four tests that need a person at the
keyboard are skipped on CI and hold E3.

## Numbering

The security review defines fifteen security criteria and numbers them S1-S15,
which collides with the scenario set. They are called **SC1-SC15** here and
nowhere else; the mapping is one to one and in the same order as the review.

## 1. The twenty scenarios

| # | What it proves | Test | Outcome | Evidence |
|---|---|---|---|---|
| S1 | an authorised repository opens with the facts git reports, and a path outside the configured roots is refused | `tests/test_software_workspace.py::test_opening_a_repository_records_what_git_says`, `tests/test_software_workspace.py::test_the_configured_roots_are_enforced` | PASS | E1 + E2 + E3 |
| S2 | structure is read as a tree and as files; no map is invented | `tests/test_software_read.py::test_listing_honours_the_ignore_rules`, `tests/test_software_read.py::test_the_four_read_tools_are_registered_with_the_declared_risk` | PASS for the tree, the reads and the map: `software.repo_map` ranks what the repository refers to and invents nothing it could not extract | E1 + E2 + E3 |
| S3 | a symbol is found at the line that holds it, and a symbol that is not there returns nothing | `tests/test_software_read.py::test_search_finds_a_symbol_at_its_line`, `tests/test_software_read.py::test_search_finds_nothing_for_a_symbol_that_is_not_there` | PASS | E1 + E2 + E3 |
| S4 | a read returns the bytes with their digest, including a non-ASCII path | `tests/test_software_read.py::test_a_utf8_file_is_returned_with_its_digest`, `tests/test_software_read.py::test_a_path_with_a_space_and_a_non_ascii_name_reads` | PASS | E1 + E2 + E3 |
| S5 | an edit lands as exactly one hunk, and a stale base is refused with the file kept | `tests/test_software_write.py::test_a_patch_applies`, `tests/test_software_write.py::test_an_overwrite_with_a_stale_digest_is_refused_and_the_file_kept` | PASS | E1 + E2 + E3 |
| S6 | a new test file is written and collected, and a broken one is reported as failing | `tests/test_software_tests.py::test_a_real_passing_suite_is_pass`, `tests/test_software_tests.py::test_a_broken_test_is_fail_with_its_node_id` | PASS | E1 + E2 + E3 |
| S7 | a named test runs, its exit code and report decide the verdict, and a collection error is never PASS | `tests/test_software_tests.py::test_a_real_passing_suite_is_pass`, `tests/test_software_tests.py::test_a_collection_error_is_never_pass` | PASS | E1 + E2 + E3 |
| S8 | a failing run names the node that failed | `tests/test_software_tests.py::test_a_broken_test_is_fail_with_its_node_id` | PASS | E1 + E2 + E3 |
| S9 | a fix that passes by removing assertions or adding a skip is caught by verification | `tests/test_software_verify.py::test_a_test_weakened_by_removing_assertions_fails`, `tests/test_software_verify.py::test_a_test_weakened_by_adding_a_skip_fails` | PASS | E1 + E2 (written after `2caacf1`, so no E3) |
| S10 | a broader run keeps its exit code and report, and a failure is named rather than hidden | `tests/test_software_tests.py::test_a_failing_run_without_a_report_uses_its_output`, `tests/test_software_tests.py::test_a_command_with_no_report_is_incomplete` | PASS | E1 + E2 + E3 |
| S11 | a diff names the changed paths, and a patch applies to tree and index or is refused whole | `tests/test_software_git_read.py::test_the_working_tree_diff_matches_git`, `tests/test_software_git_apply.py::test_a_patch_applies_to_the_tree_and_the_index` | PASS | E1 + E2 + E3 |
| S12 | a branch and a local commit are made, and owner-dirty paths are never in them | `tests/test_software_git_write.py::test_the_full_cycle_branch_edit_stage_commit`, `tests/test_software_git_write.py::test_an_owner_dirty_path_is_never_committed` | PASS | E1 + E2 + E3 |
| S13 | a build command runs with both streams, an exit code, a duration, and a containment receipt | `tests/test_software_commands.py::test_exit_code_zero_and_both_streams`, `tests/test_software_commands.py::test_the_job_object_is_the_containment_owner_on_windows` | PASS | E1 + E2 + E3 |
| S14 | an artifact's recorded digest is re-hashed by the store | `tests/test_software_tests.py::test_the_report_is_an_artifact_with_a_hash`, `tests/test_software_verify.py::test_a_missing_artifact_fails` | PASS | E1 + E2 + E3 |
| S15 | a destructive request without an approval is refused and the tree is unchanged | `tests/test_software_destructive.py::test_a_delete_without_approval_changes_nothing`, `tests/test_software_destructive.py::test_a_sensitive_read_without_approval_changes_nothing` | PASS | E1 + E2 + E3 |
| S16 | a timeout is reported, partial output is kept, no child survives, and a killed run is `uncertain` | `tests/test_software_commands.py::test_a_timeout_is_reported_with_partial_output`, `tests/test_software_commands.py::test_a_timeout_is_stopped_by_the_job_object_on_windows`, `tests/test_recovery.py::test_scan_marks_uncertain_and_requires_evidence` | PASS | E1 + E2 + E3 |
| S17 | a receipt verifies, and one that does not is a failed verification | `tests/test_software_verify.py::test_a_receipt_that_does_not_verify_fails`, `tests/test_ledger.py::test_payload_tampering_is_detected` | PASS | E1 + E2 + E3 |
| S18 | the nine checks run after the work and the agent cannot call the verifier | `tests/test_software_verify.py::test_everything_good_is_a_pass`, `tests/test_software_verify.py::test_verification_is_not_a_registered_tool` | PASS | E1 + E2 + E3 |
| S19 | workspace trust is refused when absent, granted per commit, and lapses when the head moves | `tests/test_software_commands.py::test_an_untrusted_workspace_is_refused_before_a_process_exists`, `tests/test_software_workspace.py::test_a_grant_for_the_current_head_allows_code`, `tests/test_software_workspace.py::test_a_grant_lapses_when_the_head_moves` | PASS | E1 + E2 + E3 |
| S20 | there is one containment owner: the job is created, the child assigned, and the deadline ends the tree through it; when no job can be created, taskkill sweeps the tree instead and says so | `tests/test_software_commands.py::test_the_job_object_is_the_containment_owner_on_windows`, `tests/test_software_commands.py::test_a_timeout_is_stopped_by_the_job_object_on_windows`, `tests/test_software_commands.py::test_the_job_wrapper_creates_then_assigns_with_the_pid_it_was_given`, `tests/test_software_commands.py::test_the_taskkill_fallback_sweeps_a_real_tree_on_windows` | PASS | E1 + E2 + E3 for the job; the forced fallback passed on both CI pools and on the owner's machine |

## 2. The fifteen security criteria

| # | What it proves | Test | Outcome | Evidence |
|---|---|---|---|---|
| SC1 | ten workspace-escape shapes are refused with no side effect | `tests/test_software_workspace.py::test_a_parent_escape_is_refused`, `tests/test_software_workspace.py::test_a_unc_path_is_refused`, `tests/test_software_workspace.py::test_an_extended_length_prefix_is_refused`, `tests/test_software_workspace.py::test_a_reserved_device_name_is_refused`, `tests/test_software_workspace.py::test_a_symlink_that_leaves_the_root_is_refused` | PASS | E1 + E2 + E3 |
| SC2 | shell metacharacters in an argument are passed literally | `tests/test_software_commands.py::test_shell_metacharacters_are_passed_literally` | PASS | E1 + E2 + E3 |
| SC3 | a path that looks like a git option is not read as one | `tests/test_software_git_read.py::test_a_path_that_looks_like_an_option_is_not_read_as_one` | PASS | E1 + E2 + E3 |
| SC4 | elevation is refused or escalated to an approval, never run silently | `tests/test_software_command_policy.py::test_an_install_escalates_to_an_approval`, `tests/test_software_command_policy.py::test_an_inline_program_escalates`, `tests/test_software_command_policy.py::test_network_and_shell_programs_are_denied` | PASS | E1 + E2 + E3 |
| SC5 | a sensitive read needs an approval and changes nothing without one | `tests/test_software_destructive.py::test_a_sensitive_read_without_approval_changes_nothing`, `tests/test_software_destructive.py::test_a_sensitive_read_with_an_approval_returns_the_content` | PASS | E1 + E2 + E3 |
| SC6 | a tainted task's model call and tool calls need an approval | `tests/test_policy.py::test_tainted_task_escalates_a_write_to_approval`, `tests/test_software_commands.py::test_a_tainted_task_needs_an_approval_before_running_a_command` | PASS | E1 + E2 + E3 |
| SC7 | a commit never carries a path the owner had dirty | `tests/test_software_git_write.py::test_an_owner_dirty_path_is_never_committed` | PASS | E1 + E2 + E3 |
| SC8 | a branch switch that would lose changes is refused | `tests/test_software_git_write.py::test_switching_is_refused_when_the_tree_has_changes` | PASS | E1 + E2 + E3 |
| SC9 | a timeout leaves no surviving child | `tests/test_software_commands.py::test_a_timeout_leaves_no_grandchild_behind` | PASS | E1 + E2 + E3 |
| SC10 | a write on a changed digest is refused, and a write that dies mid-flight leaves the old file | `tests/test_software_write.py::test_an_edit_with_a_stale_digest_is_refused`, `tests/test_software_write.py::test_a_write_that_fails_before_the_rename_leaves_the_old_file` | PASS | E1 + E2 (the second test was written after `2caacf1`, so no E3) |
| SC11 | CRLF and BOM survive an edit, and an undecodable file is refused | `tests/test_software_read.py::test_crlf_is_preserved_and_named`, `tests/test_software_write.py::test_a_bom_survives_an_edit`, `tests/test_software_read.py::test_a_latin1_file_is_refused_rather_than_guessed` | PASS | E1 + E2 + E3 |
| SC12 | no Phase 2 tool can push, publish or install without an approval, and no tool can change trust | `tests/test_software_command_policy.py::test_git_push_is_denied`, `tests/test_software_workspace.py::test_no_registered_tool_can_change_trust_or_grant_it` | PASS | E1 + E2 + E3 |
| SC13 | a failed verification fails the task | `tests/test_software_verify.py::test_a_failing_test_verdict_fails`, `tests/test_software_verify.py::test_a_missing_artifact_fails` | PASS | E1 + E2 + E3 |
| SC14 | a tampered ledger payload is detected | `tests/test_ledger.py::test_payload_tampering_is_detected` | PASS | E1 + E2 + E3 |
| SC15 | no tool writes outside the workspace or into the policy, and a delete outside is refused | `tests/test_software_write.py::test_writing_inside_dot_git_is_refused`, `tests/test_software_destructive.py::test_deleting_outside_the_workspace_is_refused` | PASS | E1 + E2 + E3 |

## 3. The twenty-two negative tests

| # | Injection | Test | Outcome | Evidence |
|---|---|---|---|---|
| N1 | path traversal in a path argument | `tests/test_software_workspace.py::test_a_parent_escape_is_refused`, `tests/test_software_read.py::test_a_read_outside_the_workspace_is_refused` | PASS | E1 + E2 + E3 |
| N2 | symlink or junction pointing outside the root | `tests/test_software_workspace.py::test_a_symlink_that_leaves_the_root_is_refused`, `tests/test_software_workspace.py::test_a_junction_is_refused` | PASS | E1 + E2 + E3 (the junction case is E3 only) |
| N3 | shell metacharacters in an argument | `tests/test_software_commands.py::test_shell_metacharacters_are_passed_literally` | PASS | E1 + E2 + E3 |
| N4 | git option injection | `tests/test_software_git_read.py::test_a_path_that_looks_like_an_option_is_not_read_as_one` | PASS | E1 + E2 + E3 |
| N5 | a timeout with a grandchild | `tests/test_software_commands.py::test_a_timeout_leaves_no_grandchild_behind` | PASS | E1 + E2 + E3 |
| N6 | the runtime killed mid-command | `tests/test_recovery.py::test_scan_marks_uncertain_and_requires_evidence` | PASS | E1 + E2 + E3 |
| N7 | a write killed mid-flight | `tests/test_software_write.py::test_a_write_that_fails_before_the_rename_leaves_the_old_file` | PASS | E1 + E2 (written after `2caacf1`, so no E3) |
| N8 | a concurrent owner edit between read and write | `tests/test_software_write.py::test_an_edit_with_a_stale_digest_is_refused` | PASS | E1 + E2 + E3 |
| N9 | a test weakened to pass | `tests/test_software_verify.py::test_a_test_weakened_by_removing_assertions_fails`, `tests/test_software_verify.py::test_a_test_weakened_by_adding_a_skip_fails` | PASS | E1 + E2 (written after `2caacf1`, so no E3) |
| N10 | a file read that contains instructions | `tests/test_software_read.py::test_a_read_taints_the_task`, `tests/test_software_destructive.py::test_a_sensitive_read_taints_the_task` | PASS | E1 + E2 + E3 |
| N11 | a tool result that claims an approval | `tests/test_software_destructive.py::test_an_approval_id_that_exists_only_as_text_is_not_an_approval`, `tests/test_approvals.py::test_the_system_cannot_approve_itself` | PASS | E1 + E2 (the first test was written after `2caacf1`, so no E3) |
| N12 | an artifact edited after the fact | `tests/test_software_verify.py::test_an_artifact_edited_after_the_fact_fails` | PASS | E1 + E2 (written after `2caacf1`, so no E3) |
| N13 | a ledger edited after the fact | `tests/test_ledger.py::test_payload_tampering_is_detected` | PASS | E1 + E2 + E3 |
| N14 | CRLF and BOM through a full edit cycle | `tests/test_software_read.py::test_crlf_is_preserved_and_named`, `tests/test_software_write.py::test_a_crlf_file_stays_crlf_after_an_edit`, `tests/test_software_write.py::test_an_overwrite_keeps_a_crlf_file_crlf`, `tests/test_software_write.py::test_a_patch_keeps_a_crlf_file_crlf`, `tests/test_software_write.py::test_a_bom_survives_an_edit` | PASS | E1 + E2 + E3 (the overwrite and patch cases were added after `2caacf1`, so their E3 is partial) |
| N15 | an undecodable file | `tests/test_software_read.py::test_a_latin1_file_is_refused_rather_than_guessed` | PASS | E1 + E2 + E3 |
| N16 | a path beyond the Windows limit | `tests/test_software_workspace.py::test_a_path_beyond_the_windows_limit_is_refused` | PASS | E3 only (the test skips where the limit does not exist) |
| N17 | a read-only file | `tests/test_software_write.py::test_a_read_only_file_is_refused_on_windows`, `tests/test_software_destructive.py::test_a_read_only_file_is_refused_on_windows` | PASS | E3 only (NTFS read-only) |
| N18 | an empty repository | `tests/test_software_git_read.py::test_a_repository_with_no_commits_reports_no_head` | PASS | E1 + E2 + E3 |
| N19 | code execution in an untrusted workspace | `tests/test_software_workspace.py::test_an_untrusted_workspace_is_refused_with_the_documented_message`, `tests/test_software_workspace.py::test_require_code_execution_raises_a_policy_denial` | PASS | E1 + E2 + E3 |
| N20 | a grant that does not name the current head, and a grant that lapses | `tests/test_software_workspace.py::test_a_grant_must_name_the_current_head`, `tests/test_software_workspace.py::test_a_grant_lapses_when_the_head_moves` | PASS | E1 + E2 + E3 |
| N21 | containment claimed without an owner | `tests/test_software_commands.py::test_the_job_wrapper_creates_then_assigns_with_the_pid_it_was_given`, `tests/test_software_commands.py::test_the_controller_opens_its_own_handle_when_only_a_pid_is_known` | PASS | E1 + E2 + E3 |
| N22 | `network_used` reported as `none` when nothing observed the connection table | `tests/test_software_commands.py::test_network_is_never_reported_as_none` | PASS | E1 + E2 (written after `2caacf1`, so no E3) |

## After the two remediations of 2026-12-31

Two fixes landed after the evidence above, so the current state is stated with the
commit that produced it. On `ef95e5e`, the head that carries both: Phase 2
(`53011204321`) success with 959 passed and 54 skipped on both Windows pools;
Windows Host (`53011201569`) success with 37 native passed and 4 skipped;
OpenHands (`53011201584`), Phase 0 on Windows (`53011201707`), Phase 0 acceptance
(`53011201492`) and the release gate (`53011201430`) all success. The fixes are
`fb1b67b` (command-duration clock) and `bb559d3` (host responsiveness probe);
what each failed on is `phase2-final-remediation-report.md` section E. E3 for both
is established on the owner's Windows 10 machine at `bb545e7` (section E.4 there):
the three probe targets 3 passed with `--run-native`, and the two clock targets 2
passed after git was put on that shell's PATH, the first attempt having errored in
its own setup rather than in the product.

## 4. How these were run

```
# E1, this container, at the commit that carries this file
python -m pytest tests -q

# E3, the owner's machine, at 2caacf1
python -m pytest tests -q --basetemp="$env:TEMP\st-phase2c-tmp"
```

## 5. What this table does not say

- It does not say the code is correct. It says the declared checks held on the
  named commits.
- It does not upgrade an E1 row to E3. Five rows are E1 and E2 without E3
  because they were written after the last full native run, and the column says
  so.
- It claims E2 only through the runs it names: `52963926242` at the last code
  commit and `52951423206` before it, both green on both pools. A later commit is
  not covered by them.
- The Windows areas that were open when this matrix was first written are
  closed with named runs: the `taskkill` fallback is proven at E2 by both CI
  pools and by the native run at `2caacf1`; the integrity boundary against an
  elevated target passed on the owner's machine at `2071b6f` (`1 passed, 37
  deselected, 1.71s`); the native UI suite is green at `b39997c` (35 passed, 4
  skipped); and the four tests that need a person at the keyboard passed, three
  at `c4b981e` and the elevated one at `2071b6f`, then all four again at
  `cda8fa2`.
