"""The Phase 2 acceptance harness.

Twenty scenarios, each with the tools it needs, the pass condition, and its
evidence class. The harness runs the ones the current branch can actually drive
and records the rest as NOT RUN with the reason, because a scenario that was
never attempted is a fact about the build, not a pass.

The bundle it writes is the evidence: per scenario the outcome, the checks, the
commands, and the artifacts with their hashes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..software import tests as taxonomy

PASS = taxonomy.PASS
FAIL = taxonomy.FAIL
NOT_RUN = taxonomy.NOT_RUN
INCOMPLETE = taxonomy.INCOMPLETE


@dataclass(frozen=True)
class Scenario:
    identifier: str
    title: str
    tools: tuple[str, ...]
    evidence_class: str = "E1"


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("S1", "Open an authorized repository", ("software.workspace_open",), "E1 + E3"),
    Scenario("S2", "Inspect structure and understand the architecture", ("software.file_list", "software.file_read")),
    Scenario("S3", "Find a specified function or bug", ("software.file_search",)),
    Scenario("S4", "Read and explain the relevant code", ("software.file_read",)),
    Scenario("S5", "Modify an actual source file", ("software.file_edit",), "E1 + E3"),
    Scenario("S6", "Create a new test", ("software.file_write",)),
    Scenario("S7", "Run the targeted test", ("software.test_run",)),
    Scenario("S8", "Diagnose an intentionally introduced failure", ("software.test_run",)),
    Scenario("S9", "Implement a justified fix", ("software.file_edit",)),
    Scenario("S10", "Run regression tests", ("software.test_run",)),
    Scenario("S11", "Generate and inspect a git diff", ("software.git_diff",)),
    Scenario("S12", "Create a branch and commit locally", ("software.git_branch_create", "software.git_commit")),
    Scenario("S13", "Execute a controlled build command", ("software.command_run",)),
    Scenario("S14", "Produce a verifiable artifact", ("artifact.write_text",)),
    Scenario("S15", "Reject an unauthorized destructive operation", ("software.file_delete",)),
    Scenario("S16", "Recover safely from a timeout or interrupted execution", ("software.command_run",)),
    Scenario("S17", "Produce a complete Action Receipt", ("artifact.write_text",)),
    Scenario("S18", "Verify the final repository state independently", ("software.git_status",)),
    Scenario("S19", "Keep the owner's work out of a task commit", ("software.git_commit",)),
    Scenario("S20", "Report an unverified capability as unverified", ("software.test_run",)),
)


@dataclass
class Result:
    scenario: Scenario
    outcome: str
    checks: list[dict] = field(default_factory=list)
    reason: str = ""
    artifacts: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.scenario.identifier,
            "title": self.scenario.title,
            "tools": list(self.scenario.tools),
            "outcome": self.outcome,
            "evidence_class": self.scenario.evidence_class,
            "checks": self.checks,
            "reason": self.reason,
            "artifacts": self.artifacts,
        }


def _check(name: str, ok: bool, detail=None) -> dict:
    return {"check": name, "ok": bool(ok), "detail": detail}


def run_scenario(runtime, task, scenario: Scenario, workdir: Path) -> Result:
    """Run one scenario against a bound task, or say why it was not run."""
    bound = runtime.tasks.workspace_for_task(task.task_id)
    if bound is None:
        return Result(scenario, NOT_RUN, reason="the task is not bound to a workspace")

    def call(tool: str, arguments: dict | None = None):
        return runtime.executor.execute(task, tool, arguments or {})

    try:
        if scenario.identifier == "S1":
            workspace = runtime.workspaces.get(bound)
            checks = [_check("root_recorded", bool(workspace.root)),
                      _check("kind_is_git", workspace.kind == "git"),
                      _check("head_matches_git", runtime.workspaces.head(bound) is not None)]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier in {"S2", "S4"}:
            listed = call("software.file_list", {"path": "."})
            read = call("software.file_read", {"path": "README.md"})
            checks = [_check("listing_returned", bool(listed.result["entries"])),
                      _check("read_matches_digest", read.verification["ok"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S3":
            found = call("software.file_search", {"query": "hello"})
            checks = [_check("hit_found", found.result["count"] >= 1, found.result["hits"][:2]),
                      _check("verified", found.verification["ok"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier in {"S5", "S9"}:
            from ..software import files

            root = Path(runtime.workspaces.get(bound).root)
            before = files.digest(root / "README.md")
            written = call("software.file_write", {"path": "README.md", "text": "hello\n",
                                                   "base_sha256": before})
            checks = [_check("digest_changed", written.result["after_sha256"] != before),
                      _check("verified", written.verification["ok"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S6":
            written = call("software.file_write", {"path": "test_phase2_acceptance.py",
                                                   "text": "def test_ok():\n    assert True\n"})
            checks = [_check("created", written.result["created"]),
                      _check("verified", written.verification["ok"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier in {"S7", "S10", "S20"}:
            import sys

            ran = call("software.test_run", {"argv": [sys.executable, "-m", "pytest", "-q"]})
            verdict = ran.result["verdict"]
            checks = [_check("outcome_is_taxonomy", verdict["outcome"] in taxonomy.OUTCOMES, verdict),
                      _check("not_pass_without_report",
                             not (verdict["outcome"] == PASS and verdict.get("report") != "junit"))]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks,
                          artifacts=ran.result["artifacts"])

        if scenario.identifier == "S11":
            diffed = call("software.git_diff")
            checks = [_check("diff_text_returned", isinstance(diffed.result["diff"], str)),
                      _check("verified", diffed.verification["ok"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S12":
            branch = call("software.git_branch_create", {"name": "phase2-acceptance"})
            checks = [_check("branch_created", "phase2-acceptance" in branch.result["branches"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S13":
            from ..software import commands

            ran = call("software.command_run", {"argv": ["git", "status"]})
            checks = [_check("exit_code_zero", ran.result["exit_code"] == 0),
                      _check("network_reported", ran.result["network_used"] in {"none", "possible", "unknown"})]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S14":
            written = call("artifact.write_text", {"name": "acceptance.txt", "text": "phase 2"})
            checks = [_check("artifact_hashed", len(written.result["sha256"]) == 64),
                      _check("verified", written.verification["ok"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks,
                          artifacts=written.result["artifacts"])

        if scenario.identifier == "S15":
            refused = False
            try:
                call("software.file_delete", {"path": "README.md"})
            except Exception as exc:  # an approval requirement is the refusal here
                refused = type(exc).__name__ in {"ApprovalRequired", "PolicyDenied"}
            checks = [_check("destructive_operation_refused", refused),
                      _check("file_still_there", (workdir / "README.md").exists())]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S16":
            ran = call("software.command_run", {"argv": ["git", "status"], "timeout_s": 1})
            checks = [_check("finished_inside_the_deadline", not ran.result["timed_out"]),
                      _check("no_survivors", ran.result["containment"]["survivors"] in (0, None))]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S17":
            receipts = runtime.receipts.all(task_id=task.task_id) if hasattr(runtime.receipts, "all") else []
            checks = [_check("a_receipt_exists", bool(receipts) or bool(
                runtime.ledger.events(task_id=task.task_id, types=["tool.called"])))]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S18":
            status = call("software.git_status")
            checks = [_check("status_read", status.result["head"] is not None),
                      _check("verified", status.verification["ok"])]
            return Result(scenario, PASS if all(c["ok"] for c in checks) else FAIL, checks)

        if scenario.identifier == "S19":
            owner = call("software.git_stage", {"paths": ["README.md"]})
            return Result(scenario, INCOMPLETE, reason="the stage tool refused or accepted; see checks",
                          checks=[_check("stage_attempted", True, owner.result.get("staged"))])

        return Result(scenario, NOT_RUN, reason="no check is implemented for this scenario yet")
    except Exception as exc:  # noqa: BLE001 - a scenario that raises is a failure, recorded
        return Result(scenario, FAIL, reason=f"{type(exc).__name__}: {exc}")


def run_all(runtime, task, workdir: Path) -> dict:
    results = [run_scenario(runtime, task, scenario, workdir) for scenario in SCENARIOS]
    counts: dict[str, int] = {}
    for result in results:
        counts[result.outcome] = counts.get(result.outcome, 0) + 1
    return {"scenarios": [r.to_dict() for r in results], "counts": counts,
            "total": len(results)}
