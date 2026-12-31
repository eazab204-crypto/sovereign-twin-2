"""Command line interface: one entry point for every operation.

Exit codes are part of the contract:

    0  completed
    2  paused, waiting for an owner approval
    3  failed

Nothing here bypasses the kernel. The CLI builds the same runtime the workflow
uses and calls the same services.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .app import build_runtime
from .config import Settings
from .errors import SovereignError


def _print(payload) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def _settings(args) -> Settings:
    env = dict(os.environ)
    if getattr(args, "data_dir", None):
        env["ST_DATA_DIR"] = args.data_dir
    if getattr(args, "db", None):
        env["ST_DB_PATH"] = args.db
    return Settings.from_env(env)


def cmd_init(args) -> int:
    with build_runtime(_settings(args), start_mcp=False, build_gateway=False) as runtime:
        _print({"database": str(runtime.settings.db_path),
                "ledger": runtime.ledger.verify(),
                "tools": runtime.registry.names()})
    return 0


def cmd_status(args) -> int:
    with build_runtime(_settings(args), start_mcp=False) as runtime:
        _print({
            "settings": runtime.settings.redacted(),
            "ledger": runtime.ledger.verify(),
            "tasks": [t.to_dict() for t in runtime.tasks.list()],
            "pending_approvals": [a.to_dict() for a in runtime.approvals.pending()],
            "recovery_open": [r.to_dict() for r in runtime.recovery.open_records()],
            "tools": runtime.registry.names(),
        })
    return 0


def _cmd_providers(args) -> int:
    with build_runtime(_settings(args), start_mcp=False) as runtime:
        if runtime.gateway is None:
            _print({"error": "no gateway configured"})
            return 3
        payload = {"order": list(runtime.gateway.order), "health": runtime.gateway.health()}
        if getattr(args, "probe_inference", False):
            payload["inference"] = {
                name: runtime.gateway.probe_inference(name) for name in runtime.gateway.order
            }
        _print(payload)
        if getattr(args, "require_inference", False):
            probes = payload.get("inference") or {}
            return 0 if any(p.get("ok") for p in probes.values()) else 3
    return 0


def cmd_providers(args) -> int:  # noqa: F811 - replaced below with probe support
    return _cmd_providers(args)


def cmd_gate(args) -> int:
    from .acceptance.gate import aggregate, exit_code, load_reports

    reports: dict[str, dict] = {}
    for spec in args.report or []:
        if "=" not in spec:
            _print({"error": f"--report needs name=path, got {spec!r}"})
            return 3
        job, path = spec.split("=", 1)
        reports[job] = json.loads(Path(path).read_text(encoding="utf-8"))
    if not reports:
        _print({"error": "no reports supplied"})
        return 3
    required = [r.strip() for r in (args.require or "").split(",") if r.strip()] or None
    targeted = tuple(t.strip() for t in (getattr(args, "target", "") or "").split(",") if t.strip())
    result = aggregate(reports, required=required, targeted=targeted)
    _print(result)
    return exit_code(result)


def cmd_tools(args) -> int:
    with build_runtime(_settings(args), start_mcp=False, build_gateway=False) as runtime:
        _print([spec.to_dict() for spec in runtime.registry.all()])
    return 0


def cmd_mcp(args) -> int:
    with build_runtime(_settings(args)) as runtime:
        _print({"servers": runtime.mcp_servers, "tools": runtime.mcp.tools() if runtime.mcp else [],
                "health": runtime.mcp.health() if runtime.mcp else {}})
    return 0


def cmd_run(args) -> int:
    plan_hint = None
    if args.plan_file:
        plan_hint = json.loads(Path(args.plan_file).read_text(encoding="utf-8"))
    with build_runtime(_settings(args)) as runtime:
        project = runtime.tasks.create_project(args.project or "cli-project")
        task = runtime.tasks.create(project_id=project["project_id"], goal=args.goal,
                                    risk=args.risk or "medium")
        result = runtime.workflow.start(task.task_id, plan_hint=plan_hint)
        payload = result.to_dict()
        payload["task_id"] = task.task_id
        payload["project_id"] = project["project_id"]
        _print(payload)
        return 2 if result.interrupted else (0 if result.status == "done" else 3)


def cmd_resume(args) -> int:
    with build_runtime(_settings(args)) as runtime:
        decision = {"approved": bool(args.approve), "decided_by": args.by,
                    "note": args.note or ""}
        result = runtime.workflow.resume(args.task_id, decision)
        payload = result.to_dict()
        if result.interrupted:
            payload["status"] = "interrupted_again"
        _print(payload)
        return 2 if result.interrupted else (0 if result.status == "done" else 3)


def cmd_verify(args) -> int:
    with build_runtime(_settings(args), start_mcp=False, build_gateway=False) as runtime:
        ledger = runtime.ledger.verify()
        receipts = []
        for row in runtime.db.query("SELECT receipt_id FROM receipts ORDER BY created_at"):
            receipts.append(runtime.receipts.verify(row["receipt_id"]))
        _print({"ledger": ledger, "receipts": receipts,
                "receipts_ok": all(r["ok"] for r in receipts) if receipts else None,
                "integrity_check": runtime.db.integrity_check()})
        return 0 if ledger["ok"] and all(r["ok"] for r in receipts) else 3


def cmd_recover(args) -> int:
    with build_runtime(_settings(args), start_mcp=False, build_gateway=False) as runtime:
        if args.resolve:
            if not (args.applied or args.not_applied):
                _print({"error": "choose --applied or --not-applied with --evidence"})
                return 3
            record = runtime.recovery.resolve(
                args.resolve,
                resolution="confirmed_applied" if args.applied else "confirmed_not_applied",
                evidence=args.evidence or "",
                resolved_by=args.by,
            )
            _print(record.to_dict())
            return 0
        found = runtime.recovery.scan()
        _print({"found": [r.to_dict() for r in found],
                "open": [r.to_dict() for r in runtime.recovery.open_records()]})
        return 2 if found else 0


def cmd_acceptance(args) -> int:
    from .acceptance.scenario import run_acceptance

    settings = _settings(args)
    report = run_acceptance(settings, skip_openhands=args.skip_openhands,
                            skip_browser=args.skip_browser)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2, sort_keys=True, default=str),
                                       encoding="utf-8")
    _print(report)
    # The exit code answers one question: did anything this job was responsible
    # for actually fail? Capabilities that belong to another job are SKIPPED
    # here and are enforced by that job's own gate and by the aggregate gate.
    failed = [c["name"] for c in report.get("capabilities", []) if c["status"] == "FAIL"]
    return 3 if failed else 0


def cmd_openhands_probe(args) -> int:
    from .software.openhands_backend import OpenHandsBackend, probe_environment

    settings = _settings(args)
    backend = OpenHandsBackend(mode=settings.openhands_mode, workspace_dir=settings.openhands_workspace,
                               model=settings.gemini_model, api_key=settings.gemini_api_key,
                               remote_host=settings.openhands_host, remote_api_key=settings.openhands_api_key)
    _print({"environment": probe_environment().to_dict(), "backend": backend.probe()})
    return 0


def cmd_crash_child(args) -> int:
    from .acceptance.scenario import crash_during_effect

    crash_during_effect(_settings(args), value=args.value)
    return 0


def cmd_openhands_task(args) -> int:
    """Run one bounded software task through the engine, on the governed path.

    Used by CI and by the owner to check the backend on a real machine without
    going through a full workflow.

    The engine's actions reach the kernel and nowhere else. This builds the same
    runtime the workflow uses - the same executor, the same registry, the same
    policy - opens the scope as a workspace, binds a task to it, and hands
    ``run_bounded_task`` the governed bridge, that task and the kernel registry.
    The adapter still refuses a caller that passes none of them; that refusal is
    the fix, and nothing here loosens it. There is deliberately no flag that
    turns the bridge off.
    """
    from .native_tools import ENGINE_TOOLS
    from .software.bridge import GovernedToolExecutor
    from .software.openhands_backend import OpenHandsBackend, probe_environment

    settings = _settings(args)
    probe = probe_environment().to_dict()
    scope = Path(args.scope or (Path(settings.openhands_workspace) / "cli")).expanduser().resolve()
    scope.mkdir(parents=True, exist_ok=True)

    status = "FAIL"
    detail = ""
    try:
        with build_runtime(settings, start_mcp=False) as runtime:
            backend = OpenHandsBackend(
                mode=settings.openhands_mode, workspace_dir=settings.openhands_workspace,
                model=settings.gemini_model, api_key=settings.gemini_api_key,
                remote_host=settings.openhands_host, remote_api_key=settings.openhands_api_key,
                max_iterations=args.max_iterations)
            workspace = runtime.workspaces.by_root(scope) or runtime.workspaces.open(
                f"openhands-cli-{scope.name}", scope)
            project = runtime.tasks.create_project("openhands-cli")
            created_task = runtime.tasks.create(project_id=project["project_id"],
                                                goal=args.instruction)
            runtime.tasks.bind_workspace(created_task.task_id, workspace.workspace_id)
            task = runtime.tasks.get(created_task.task_id)
            # The kernel's own tools, and only those: the bridge is what makes the
            # engine's actions land on the executor instead of on the machine.
            bridge = GovernedToolExecutor(executor=runtime.executor,
                                          allowed_tools=set(ENGINE_TOOLS))
            result = backend.run_bounded_task(args.instruction, scope_dir=scope,
                                              bridge=bridge, task=task, registry=runtime.registry)
    except SovereignError as exc:
        _print({"probe": probe, "ok": False, "error": type(exc).__name__, "message": str(exc)})
    else:
        created = result.get("created_files") or []
        status = "PASS" if created else "FAIL"
        detail = (f"executed in mode {result.get('mode')} through the governed bridge, "
                  f"created {created}, {result.get('events')} events, "
                  f"{result.get('duration_ms')} ms")
        _print({"probe": probe, "ok": bool(created), "result": result})

    if args.report_out:
        from .acceptance.gate import SPECS
        spec = SPECS["openhands"]
        report = {
            "job": "openhands",
            "capabilities": [{
                "name": "openhands", "status": status, "detail": detail, "job": "openhands",
                "evidence": "openhands-task run", "required": spec.required, "group": spec.group,
            }],
        }
        Path(args.report_out).write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return 0 if status == "PASS" else 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sovereign-twin", description="Sovereign Twin 2.0 runtime")
    parser.add_argument("--data-dir", help="override ST_DATA_DIR")
    parser.add_argument("--db", help="override ST_DB_PATH")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create or migrate the database").set_defaults(func=cmd_init)
    sub.add_parser("status", help="runtime state").set_defaults(func=cmd_status)
    providers = sub.add_parser("providers", help="provider health, and optionally a real inference probe")
    providers.add_argument("--probe-inference", action="store_true",
                           help="send one real request per provider and report the answer")
    providers.add_argument("--require-inference", action="store_true",
                           help="exit non-zero unless at least one provider completed an inference")
    providers.set_defaults(func=cmd_providers)
    sub.add_parser("tools", help="registered tools").set_defaults(func=cmd_tools)
    sub.add_parser("mcp", help="MCP servers and tools").set_defaults(func=cmd_mcp)

    run = sub.add_parser("run", help="start a task through the workflow")
    run.add_argument("--goal", required=True)
    run.add_argument("--project", default=None)
    run.add_argument("--risk", default="medium")
    run.add_argument("--plan-file", default=None, help="JSON list of steps used if the model plan is unusable")
    run.set_defaults(func=cmd_run)

    resume = sub.add_parser("resume", help="resume a paused workflow with an owner decision")
    resume.add_argument("--task-id", required=True)
    group = resume.add_mutually_exclusive_group(required=True)
    group.add_argument("--approve", action="store_true")
    group.add_argument("--deny", action="store_true")
    resume.add_argument("--by", default="owner")
    resume.add_argument("--note", default=None)
    resume.set_defaults(func=cmd_resume)

    sub.add_parser("verify", help="verify the ledger and every receipt").set_defaults(func=cmd_verify)

    gate = sub.add_parser("gate", help="aggregate acceptance evidence into a release decision")
    gate.add_argument("--report", action="append", default=[], help="name=path to an acceptance JSON")
    gate.add_argument("--require", default="", help="comma-separated capability names that must PASS")
    gate.add_argument("--target", default="",
                      help="comma-separated optional capabilities this release enables, "
                           "which become required for this decision (for example windows_host_agent)")
    gate.set_defaults(func=cmd_gate)

    recover = sub.add_parser("recover", help="scan for, or resolve, uncertain operations")
    recover.add_argument("--resolve", default=None)
    recover.add_argument("--applied", action="store_true")
    recover.add_argument("--not-applied", action="store_true")
    recover.add_argument("--evidence", default=None)
    recover.add_argument("--by", default="owner")
    recover.set_defaults(func=cmd_recover)

    acceptance = sub.add_parser("acceptance", help="run the end-to-end acceptance scenario")
    acceptance.add_argument("--json-out", default=None)
    acceptance.add_argument("--skip-openhands", action="store_true")
    acceptance.add_argument("--skip-browser", action="store_true")
    acceptance.set_defaults(func=cmd_acceptance)

    sub.add_parser("openhands-probe", help="report whether OpenHands can run here").set_defaults(func=cmd_openhands_probe)

    oh_task = sub.add_parser("openhands-task", help="run one bounded software task through OpenHands")
    oh_task.add_argument("--instruction", required=True)
    oh_task.add_argument("--scope", default=None)
    oh_task.add_argument("--max-iterations", type=int, default=20)
    oh_task.add_argument("--report-out", default=None,
                         help="write a gate-shaped capability report for this job")
    oh_task.set_defaults(func=cmd_openhands_task)

    crash = sub.add_parser("crash-child", help=argparse.SUPPRESS)
    crash.add_argument("--value", default="acceptance-effect")
    crash.set_defaults(func=cmd_crash_child)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SovereignError as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, indent=2), file=sys.stderr)
        return 3
