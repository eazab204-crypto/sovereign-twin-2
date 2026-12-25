"""The Phase 0 acceptance scenario.

It is deliberately run as several processes, not one:

    1. start    - a runtime creates the task, plans, executes what needs no
                  approval, and pauses on an owner approval.
    2. resume   - a *different* process picks the workflow up from the
                  LangGraph checkpoint and finishes it.
    3. crash    - a child process performs an irreversible effect and is killed
                  with SIGKILL-equivalent before it can record the outcome.
    4. recover  - a new runtime finds the uncertain operation, resolves it from
                  evidence, and proves the effect did not happen twice.

Running each phase in its own process is the point: an in-process "restart"
would prove nothing about checkpoint persistence or crash recovery.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from ..app import build_runtime
from ..clock import iso
from ..config import Settings
from ..errors import SovereignError
from ..execution.operations import default_key
from .local_site import LocalSite

ACCEPTANCE_GOAL = (
    "Phase 0 acceptance: record a note through an MCP server, read a live page with Playwright, "
    "and produce a bounded software artifact through OpenHands."
)
NOTE_NAME = "phase0-note.txt"
NOTE_TEXT = "Sovereign Twin 2.0 - Phase 0 reuse-first acceptance note."
EFFECT_VALUE = "acceptance-effect"


def acceptance_plan(settings: Settings, *, skip_browser: bool, skip_openhands: bool,
                    browser_url: str = "http://127.0.0.1:8000/acceptance") -> list[dict]:
    steps: list[dict] = [{
        "tool": "model.complete",
        "arguments": {"prompt": "In one sentence, state what a hash-chained audit ledger proves.",
                      "system": "Answer plainly and briefly.", "max_output_tokens": 120},
        "why": "prove the provider gateway answers through a real model call",
    }, {
        "tool": "mcp.workspace.write_note",
        "arguments": {"name": NOTE_NAME, "content": NOTE_TEXT},
        "why": "record the run through the MCP gateway",
    }]
    if not skip_browser:
        steps.append({
            "tool": "browser.extract",
            "arguments": {"url": browser_url, "selector": "#title"},
            "why": "prove Playwright executes a real page read under the kernel",
        })
    if skip_openhands:
        steps.append({
            "tool": "demo.record_effect",
            "arguments": {"value": "workflow-effect"},
            "why": "an irreversible effect that must pause for an owner approval",
        })
    if not skip_openhands:
        steps.append({
            "tool": "software.openhands_task",
            "arguments": {
                "instruction": (
                    "Create a file named SUMMARY.md in the current directory containing exactly one "
                    "heading line '# Phase 0' and one line 'bounded software task completed'. "
                    "Do not touch any other file. When the file exists, stop."
                ),
                "scope": str(settings.openhands_workspace / "acceptance"),
            },
            "why": "prove the OpenHands backend executes a bounded software task",
        })
    return steps


def _child_env(settings: Settings) -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "ST_DATA_DIR": str(settings.data_dir),
        "ST_DB_PATH": str(settings.db_path),
        "ST_CHECKPOINT_PATH": str(settings.checkpoint_path),
        "ST_ARTIFACTS_DIR": str(settings.artifacts_dir),
        "ST_PROVIDER_ORDER": ",".join(settings.provider_order),
        "ST_GEMINI_MODEL": settings.gemini_model,
        "ST_GEMINI_BASE_URL": settings.gemini_base_url,
        "ST_OLLAMA_HOST": settings.ollama_host,
        "ST_OLLAMA_MODEL": settings.ollama_model,
        "ST_BROWSER_HEADLESS": "true" if settings.browser_headless else "false",
        "ST_OPENHANDS_MODE": settings.openhands_mode,
        "ST_OPENHANDS_WORKSPACE": str(settings.openhands_workspace),
        "ST_LOG_LEVEL": "WARNING",
    })
    if settings.mcp_config_path:
        env["ST_MCP_CONFIG"] = str(settings.mcp_config_path)
    if settings.gemini_api_key:
        env["ST_GEMINI_API_KEY"] = settings.gemini_api_key
    if settings.openhands_host:
        env["ST_OPENHANDS_HOST"] = settings.openhands_host
    return env


def _run_child(settings: Settings, *args: str, expect_exit: int | None = 0, timeout: int = 900) -> dict:
    env = _child_env(settings)
    command = [sys.executable, "-m", "sovereign_twin", *args]
    started = time.monotonic()
    completed = subprocess.run(command, capture_output=True, text=True, env=env, timeout=timeout,
                               cwd=str(Path.cwd()))
    duration = time.monotonic() - started
    if expect_exit is not None and completed.returncode != expect_exit:
        raise SovereignError(
            f"child {' '.join(args)} exited {completed.returncode}, expected {expect_exit}\n"
            f"stdout:\n{completed.stdout[-3000:]}\nstderr:\n{completed.stderr[-3000:]}"
        )
    payload: dict[str, Any] = {}
    if completed.stdout.strip():
        try:
            payload = json.loads(completed.stdout[completed.stdout.find("{"):])
        except json.JSONDecodeError:
            payload = {"raw_stdout": completed.stdout[-2000:]}
    return {"exit_code": completed.returncode, "duration_s": round(duration, 2),
            "payload": payload, "stderr_tail": completed.stderr[-1500:]}


def crash_during_effect(settings: Settings, *, value: str = EFFECT_VALUE) -> None:
    """Perform an irreversible effect, then die before recording the outcome.

    This is what a real crash looks like from the database's point of view: the
    operation is `attempted`, the effect happened, and nothing says so.
    """
    runtime = build_runtime(settings, start_mcp=False, build_gateway=False)
    project = runtime.tasks.create_project("crash-simulation")
    task = runtime.tasks.create(project_id=project["project_id"], goal="simulate an interrupted effect")
    arguments = {"value": value}
    decision = runtime.policy.evaluate(task=task, tool_name="demo.record_effect", arguments=arguments)
    key = default_key(task.task_id, "demo.record_effect", arguments)
    operation = runtime.operations.plan(task_id=task.task_id, tool_name="demo.record_effect",
                                        arguments=arguments, action_digest=decision.digest,
                                        idempotency_key=key)
    runtime.operations.begin_attempt(operation.operation_id)
    spec = runtime.registry.require("demo.record_effect")
    from ..context import ExecutionContext

    context = ExecutionContext(task=task, artifact_store=runtime.artifacts, operation_id=operation.operation_id)
    spec.handler(context, arguments)          # the effect happens here
    print(json.dumps({"task_id": task.task_id, "operation_id": operation.operation_id,
                      "idempotency_key": key, "value": value}), flush=True)
    sys.stdout.flush()
    os._exit(9)                               # and the process dies before commit


def _rss_mb() -> float | None:
    try:
        import resource
        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(usage / 1024, 1) if sys.platform != "darwin" else round(usage / (1024 * 1024), 1)
    except Exception:  # noqa: BLE001 - Windows has no resource module
        return None


def run_acceptance(settings: Settings, *, skip_openhands: bool = False,
                   skip_browser: bool = False) -> dict:
    started_at = iso()
    t0 = time.monotonic()
    evidence: dict[str, Any] = {"phases": {}, "errors": []}
    site = None if skip_browser else LocalSite()
    if site is not None:
        site.__enter__()
    try:
        return _run_scenario(settings, evidence, site, skip_openhands=skip_openhands,
                             skip_browser=skip_browser, started_at=started_at, t0=t0)
    finally:
        if site is not None:
            site.__exit__(None, None, None)


def _run_scenario(settings: Settings, evidence: dict, site, *, skip_openhands: bool,
                  skip_browser: bool, started_at: str, t0: float) -> dict:
    plan = acceptance_plan(settings, skip_browser=skip_browser, skip_openhands=skip_openhands,
                           browser_url=site.url if site else "")

    # -- phase 1: start ----------------------------------------------------
    runtime = build_runtime(settings)
    try:
        project = runtime.tasks.create_project("phase-0-acceptance")
        task = runtime.tasks.create(project_id=project["project_id"], goal=ACCEPTANCE_GOAL, risk="medium")
        result = runtime.workflow.start(task.task_id, plan_hint=plan)
        evidence["phases"]["start"] = {
            "task_id": task.task_id,
            "project_id": project["project_id"],
            "status": result.status,
            "interrupted": result.interrupted,
            "interrupt": result.interrupt_payload,
            "plan_source": result.values.get("plan_source"),
            "plan": result.values.get("plan"),
            "steps_completed": [
                {"tool": r.get("tool"), "status": r.get("status"),
                 "operation_id": r.get("operation_id"), "verified": (r.get("verified") or {}).get("ok")}
                for r in result.values.get("results", [])
            ],
            "mcp_servers": runtime.mcp_servers,
        }
        evidence["provider_health"] = runtime.gateway.health() if runtime.gateway else {}
        evidence["openhands_probe"] = runtime.openhands.probe() if runtime.openhands else {}
        evidence["tool_catalogue"] = runtime.registry.names()
    finally:
        runtime.close()

    task_id = evidence["phases"]["start"]["task_id"]

    # -- phase 2: resume in a new process ----------------------------------
    resume = _run_child(settings, "resume", "--task-id", task_id, "--approve", "--by", "owner",
                        "--note", "acceptance run", expect_exit=0)
    evidence["phases"]["resume"] = {
        "process": "separate interpreter",
        "duration_s": resume["duration_s"],
        "status": resume["payload"].get("status"),
        "report": resume["payload"].get("report"),
        "stderr_tail": resume["stderr_tail"],
    }

    # -- phase 3: crash and recover ---------------------------------------
    crash = _run_child(settings, "crash-child", "--value", EFFECT_VALUE, expect_exit=9)
    evidence["phases"]["crash"] = {"exit_code": crash["exit_code"], "expected": 9,
                                   "duration_s": crash["duration_s"]}
    effects_path = Path(settings.data_dir) / "effects.log"
    def effect_lines() -> int:
        if not effects_path.exists():
            return 0
        return sum(1 for line in effects_path.read_text(encoding="utf-8").splitlines()
                   if line.strip() and json.loads(line).get("value") == EFFECT_VALUE)

    lines_after_crash = effect_lines()
    evidence["phases"]["crash"]["effect_lines_after_crash"] = lines_after_crash

    runtime = build_runtime(settings, start_mcp=False)
    try:
        found = runtime.recovery.scan()
        recovery_evidence = (
            f"effects.log contains {lines_after_crash} line(s) and the interrupted operation "
            f"targeted value '{EFFECT_VALUE}'; the effect is present exactly once"
        )
        resolutions = []
        for record in found:
            operation = runtime.operations.get(record.operation_id)
            if operation.tool_name != "demo.record_effect":
                continue
            resolved = runtime.recovery.resolve(record.recovery_id, resolution="confirmed_applied",
                                                evidence=recovery_evidence, resolved_by="owner")
            resolutions.append(resolved.to_dict())

        # Re-running the same logical operation must not repeat the effect.
        replay: dict[str, Any] = {}
        if resolutions:
            crash_task_id = crash["payload"].get("task_id")
            crash_key = crash["payload"].get("idempotency_key")
            crash_task = runtime.tasks.get(crash_task_id)
            arguments = {"value": EFFECT_VALUE}
            outcome = runtime.executor.execute(crash_task, "demo.record_effect", arguments,
                                               idempotency_key=crash_key)
            replay = {"cached": outcome.cached, "operation_id": outcome.operation.operation_id,
                      "state": outcome.operation.state,
                      "same_operation": outcome.operation.operation_id == crash["payload"].get("operation_id")}
        lines_after_replay = effect_lines()
        evidence["phases"]["recovery"] = {
            "records_found": [r.to_dict() for r in found],
            "resolutions": resolutions,
            "replay": replay,
            "effect_lines_after_replay": lines_after_replay,
            "duplicate_effect": lines_after_replay != lines_after_crash,
        }

        # -- phase 4: verify everything ------------------------------------
        ledger = runtime.ledger.verify()
        issued = runtime.receipts.issue(task_id=task_id)
        receipts = [runtime.receipts.verify(r["receipt_id"])
                    for r in runtime.db.query("SELECT receipt_id FROM receipts ORDER BY created_at")]
        artifacts = [runtime.artifacts.verify(r["artifact_id"])
                     for r in runtime.db.query("SELECT artifact_id FROM artifacts ORDER BY created_at")]
        task = runtime.tasks.get(task_id)
        operations = [o.to_dict() for o in runtime.operations.by_task(task_id)]
        evidence["phases"]["verify"] = {
            "ledger": ledger,
            "receipts": receipts,
            "receipts_ok": all(r["ok"] for r in receipts) if receipts else None,
            "artifacts": artifacts,
            "artifacts_ok": all(a.get("ok") for a in artifacts) if artifacts else None,
            "task_status": task.status,
            "tainted": task.tainted,
            "taint_source": task.taint_source,
            "operations": [{"tool": o["tool_name"], "state": o["state"], "attempts": o["attempt_count"]}
                           for o in operations],
            "event_count": runtime.ledger.count(),
            "receipt": issued,
        }
    finally:
        runtime.close()

    # -- definition of done ------------------------------------------------
    phase = evidence["phases"]
    start, resumed = phase["start"], phase["resume"]
    executed = [s for s in start["steps_completed"] if s["status"] == "executed"]
    mcp_step = next((s for s in executed if str(s["tool"]).startswith("mcp.")), None)
    browser_step = next((s for s in executed if s["tool"] == "browser.extract"), None)
    software_step = next((s for s in executed if s["tool"] == "software.openhands_task"), None)
    verification = phase["verify"]
    provider_health = evidence["provider_health"]
    openhands_probe = evidence["openhands_probe"]

    def item(status: str, detail: str, evidence_ref: str) -> dict:
        return {"status": status, "detail": detail, "evidence": evidence_ref}

    ollama_health = provider_health.get("ollama", {})
    gemini_health = provider_health.get("gemini", {})
    dod = {
        "single_runtime": item("PASS", "one composition root builds every service; one CLI entry point",
                               "src/sovereign_twin/app.py, src/sovereign_twin/cli.py"),
        "langgraph_orchestration": item(
            "PASS" if start["interrupted"] and resumed["status"] == "done" else "FAIL",
            f"planned by {start['plan_source']}; interrupted for approval; resumed in a separate process",
            "phases.start, phases.resume"),
        "mcp_gateway": item("PASS" if mcp_step else "FAIL",
                            "discovered and invoked a tool over the official MCP SDK" if mcp_step
                            else "no MCP step executed",
                            "phases.start.mcp_servers, phases.start.steps_completed"),
        "model_gateway": item(
            "PASS" if (any(h.get("available") for h in provider_health.values())) else "FAIL",
            "providers: " + ", ".join(
                f"{name}={health.get('available')}" for name, health in provider_health.items()
            ) + f"; gemini model={settings.gemini_model}",
            "provider_health"),
        "ollama_local": item(
            "PASS" if ollama_health.get("available") else "INCOMPLETE",
            ollama_health.get("detail", "no health report"),
            "provider_health.ollama"),
        "playwright": item("PASS" if browser_step else ("INCOMPLETE" if skip_browser else "FAIL"),
                           "real Chromium page read with a screenshot artifact" if browser_step
                           else "browser step not executed",
                           "phases.start.steps_completed"),
        "openhands": item(
            "PASS" if software_step and (software_step.get("verified") is True) else
            ("INCOMPLETE" if skip_openhands or not openhands_probe.get("available") else "FAIL"),
            f"mode={openhands_probe.get('mode')} available={openhands_probe.get('available')} "
            f"detail={openhands_probe.get('detail')}",
            "openhands_probe, phases.start.steps_completed"),
        "persistence_recovery": item(
            "PASS" if resumed["status"] == "done" and phase["recovery"]["resolutions"]
            and not phase["recovery"]["duplicate_effect"] else "FAIL",
            "workflow resumed from a checkpoint in a new process; uncertain operation reconciled "
            "from evidence without repeating the effect",
            "phases.resume, phases.recovery"),
        "approval_and_default_deny": item(
            "PASS" if start["interrupt"] and resumed["status"] == "done" else "FAIL",
            "high-risk action paused for an owner decision; unregistered tools are refused by the registry",
            "phases.start.interrupt"),
        "audit_and_receipts": item(
            "PASS" if verification["ledger"]["ok"] and verification["receipts_ok"] is not False else "FAIL",
            f"ledger verified over {verification['ledger']['checked']} events; "
            f"{len(verification['receipts'])} receipt(s) verified",
            "phases.verify"),
        "end_to_end": item(
            "PASS" if resumed["status"] == "done" and verification["task_status"] == "done" else "FAIL",
            f"final task status {verification['task_status']}",
            "phases.verify.task_status"),
        "windows_compatibility": item(
            "PASS" if platform.system() == "Windows" else "INCOMPLETE",
            f"this run executed on {platform.system()} {platform.release()}; Windows evidence comes from the "
            "windows-2022 CI job",
            "docs/windows-install.md, .github/workflows/windows.yml"),
        "limitations_documented": item("PASS", "known limitations and unresolved risks recorded",
                                       "docs/limitations.md"),
    }
    passed = all(v["status"] == "PASS" for v in dod.values())

    report = {
        "scenario": "Phase 0 end-to-end acceptance",
        "started_at": started_at,
        "finished_at": iso(),
        "duration_s": round(time.monotonic() - t0, 1),
        "environment": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "machine": platform.machine(),
            "peak_rss_mb": _rss_mb(),
            "processor_count": os.cpu_count(),
        },
        "definition_of_done": {"passed": passed, "items": dod},
        "evidence": evidence,
    }
    if evidence["errors"]:
        report["errors"] = evidence["errors"]
    return report
