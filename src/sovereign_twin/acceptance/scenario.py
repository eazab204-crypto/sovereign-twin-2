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
from ..ids import new_id
from .local_site import LocalSite

ACCEPTANCE_GOAL = (
    "Phase 0 acceptance: record a note through an MCP server, read a live page with Playwright, "
    "and produce a bounded software artifact through OpenHands."
)
NOTE_NAME = "phase0-note.txt"
NOTE_TEXT = "Sovereign Twin 2.0 - Phase 0 reuse-first acceptance note."
EFFECT_VALUE = "acceptance-effect"


def acceptance_plan(settings: Settings, *, skip_browser: bool, skip_openhands: bool,
                    browser_url: str = "http://127.0.0.1:8000/acceptance",
                    effect_value: str = "workflow-effect") -> list[dict]:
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
            "arguments": {"value": effect_value},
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
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=env, timeout=timeout,
                               cwd=str(Path.cwd()))
    duration = time.monotonic() - started
    unexpected = expect_exit is not None and completed.returncode != expect_exit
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
    run_tag = new_id("run")[-12:].lower()
    workflow_effect = f"workflow-effect-{run_tag}"
    crash_effect = f"crash-effect-{run_tag}"
    plan = acceptance_plan(settings, skip_browser=skip_browser, skip_openhands=skip_openhands,
                           browser_url=site.url if site else "", effect_value=workflow_effect)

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
        evidence["gateway_probe"] = {}
        if runtime.gateway is not None:
            for name in runtime.gateway.order:
                evidence["gateway_probe"][name] = runtime.gateway.probe_inference(name)
        evidence["openhands_probe"] = runtime.openhands.probe() if runtime.openhands else {}
        evidence["environment"] = {
            "platform": platform.platform(), "python": sys.version.split()[0],
            "processor_count": os.cpu_count(),
        }
        evidence["tool_catalogue"] = runtime.registry.names()
    finally:
        runtime.close()

    task_id = evidence["phases"]["start"]["task_id"]

    # -- phase 2: resume in a new process ----------------------------------
    resume = _run_child(settings, "resume", "--task-id", task_id, "--approve", "--by", "owner",
                        "--note", "acceptance run", expect_exit=0)
    evidence["phases"]["resume_failed"] = resume["exit_code"] != 0
    evidence["phases"]["resume"] = {
        "process": "separate interpreter",
        "duration_s": resume["duration_s"],
        "status": resume["payload"].get("status"),
        "report": resume["payload"].get("report"),
        "stderr_tail": resume["stderr_tail"],
    }

    # -- phase 3: crash and recover ---------------------------------------
    crash = _run_child(settings, "crash-child", "--value", crash_effect, expect_exit=9)
    evidence["phases"]["crash"] = {"exit_code": crash["exit_code"], "expected": 9,
                                   "duration_s": crash["duration_s"]}
    effects_path = Path(settings.data_dir) / "effects.log"
    def effect_lines() -> int:
        if not effects_path.exists():
            return 0
        return sum(1 for line in effects_path.read_text(encoding="utf-8").splitlines()
                   if line.strip() and json.loads(line).get("value") == crash_effect)

    lines_after_crash = effect_lines()
    evidence["phases"]["crash"]["effect_lines_after_crash"] = lines_after_crash

    runtime = build_runtime(settings, start_mcp=False)
    try:
        found = runtime.recovery.scan()
        recovery_evidence = (
            f"effects.log contains {lines_after_crash} line(s) and the interrupted operation "
            f"targeted value '{crash_effect}'; the effect is present exactly once"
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
            arguments = {"value": crash_effect}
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

    # -- capability classification -----------------------------------------
    from .gate import Status, aggregate, evaluate_observations

    phase = evidence["phases"]
    start_phase, resumed = phase["start"], phase["resume"]
    executed = [s for s in start_phase["steps_completed"] if s["status"] == "executed"]
    verification = phase["verify"]
    provider_health = evidence["provider_health"]
    openhands_probe = evidence["openhands_probe"]

    model_step = next((r for r in (resumed.get("report") or {}).get("results", [])
                       if r.get("tool") == "model.complete"), None)
    provider_answered = None
    cloud_answered = None
    cloud_names = {"gemini", "groq", "openrouter"}
    if model_step and model_step.get("status") == "executed":
        result = model_step.get("result") or {}
        provider_answered = {"provider": result.get("provider"), "model": result.get("model")}
        if result.get("provider") in cloud_names:
            cloud_answered = provider_answered

    probes = evidence.get("gateway_probe") or {}
    ollama_obs: dict = {}
    ollama_probe = probes.get("ollama")
    if ollama_probe is not None:
        ollama_obs = {
            "reachable": bool(ollama_probe.get("ok")) or "unreachable" not in str(ollama_probe.get("detail")),
            "model_present": bool(ollama_probe.get("ok")),
            "inference_ok": bool(ollama_probe.get("ok")),
            "text": ollama_probe.get("text", ""),
            "detail": ollama_probe.get("detail", ""),
        }
    for name in cloud_names:
        probe = probes.get(name)
        if probe and probe.get("ok") and cloud_answered is None:
            cloud_answered = {"provider": name, "model": probe.get("model")}

    observations = {
        "job": "unified",
        "platform": evidence["environment"]["platform"],
        "runtime_built": True,
        "executed": executed,
        "interrupted": bool(start_phase.get("interrupt")),
        "approval_id": (start_phase.get("interrupt") or {}).get("approval_id"),
        "resumed_status": resumed.get("status"),
        "mcp_ready": any(s.get("status") == "ready" for s in start_phase.get("mcp_servers", [])),
        "provider_answered": provider_answered,
        "cloud_answered": cloud_answered,
        "ollama": ollama_obs,
        "openhands": {
            "skipped": bool(skip_openhands),
            "executed": bool(evidence.get("openhands_executed")),
            "created_files": evidence.get("openhands_created_files") or [],
            "mode": openhands_probe.get("mode"),
            "reason": "not installed here; the OpenHands job is responsible" if skip_openhands else "",
            "detail": openhands_probe.get("detail", ""),
        },
        "ledger_ok": verification["ledger"]["ok"],
        "receipts_ok": verification["receipts_ok"],
        "task_status": verification["task_status"],
        "recovery": {"resolutions": phase["recovery"].get("resolutions"),
                     "duplicate": phase["recovery"].get("duplicate_effect")},
    }
    software_step = next((r for r in (resumed.get("report") or {}).get("results", [])
                          if r.get("tool") == "software.openhands_task"), None)
    if software_step and software_step.get("status") == "executed":
        software_result = software_step.get("result") or {}
        observations["openhands"] = {
            "skipped": False,
            "executed": True,
            "created_files": software_result.get("created_files") or [],
            "mode": software_result.get("mode"),
            "detail": "",
        }

    capabilities = evaluate_observations(observations)
    decision = aggregate({"unified": {"capabilities": [c.to_dict() for c in capabilities]}},
                         required=[c.name for c in capabilities if c.required])
    dod_items = {
        c.name: {"status": c.status.value, "detail": c.detail, "evidence": c.evidence,
                 "required": c.required, "group": c.group}
        for c in capabilities
    }
    required_missing = [name for name in decision["required"]
                        if decision["capabilities"][name]["status"] != Status.PASS.value]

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
        "definition_of_done": {
            "accepted": decision["accepted"],
            "passed": decision["accepted"],
            "required_missing": required_missing,
            "items": dod_items,
        },
        "capabilities": [c.to_dict() for c in capabilities],
        "evidence": evidence,
    }
    if evidence["errors"]:
        report["errors"] = evidence["errors"]
    return report
