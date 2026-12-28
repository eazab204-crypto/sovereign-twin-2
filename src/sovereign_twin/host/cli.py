"""The host entry point: ``python -m sovereign_twin.host``.

A separate path, not a change to the existing one. It builds the same runtime
through the unchanged ``build_runtime`` and registers the five host tools
afterwards, which is the whole difference: the Phase 0 CLI is untouched, and a
machine with the host disabled behaves exactly as it did before.

Exit codes are the Phase 0 contract: 0 completed, 2 waiting for an approval,
3 failed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from ..app import build_runtime
from ..config import Settings
from ..errors import SovereignError
from .config import HostSettings
from .policy import install_host_policy
from ..browser.tools import register_browser_tools, task_state_checker
from .windows_tools import register_windows_tools

EXIT_OK = 0
EXIT_APPROVAL = 2
EXIT_FAILED = 3


def _print(payload) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def _settings(args) -> Settings:
    env = dict(os.environ)
    if getattr(args, "data_dir", None):
        env["ST_DATA_DIR"] = args.data_dir
    if getattr(args, "db", None):
        env["ST_DB_PATH"] = args.db
    return Settings.from_env(env)


def _host_settings(args=None) -> HostSettings:
    """Host settings from the environment, or switched on for this command.

    ``--enabled`` exists because an environment variable name does not always
    survive being typed on someone else's machine: ST_HOST_ENABLED can arrive as
    ST___ENABLED, which looks like a host that refused to start.
    """
    settings = HostSettings.from_env()
    if args is not None and getattr(args, "enabled", False) and not settings.enabled:
        import dataclasses

        settings = dataclasses.replace(settings, enabled=True)
    return settings


def cmd_tools(args) -> int:
    host = _host_settings(args)
    with build_runtime(_settings(args), start_mcp=False, build_gateway=False) as runtime:
        registered = register_windows_tools(runtime.registry, host, runtime.artifacts)
        # The capability-completion browser surface registers on the host entry
        # point, so the Phase 0 registry keeps exactly the tools it had.
        if host.enabled:
            registered = registered + register_browser_tools(
                runtime.registry, data_dir=runtime.settings.data_dir,
                headless=runtime.settings.browser_headless,
                timeout_ms=runtime.settings.browser_timeout_ms,
                task_active=task_state_checker(runtime.tasks),
            )
        if registered:
            install_host_policy(runtime)
        _print({
            "host_enabled": host.enabled,
            "registered": registered,
            "tools": [runtime.registry.require(name).to_dict() for name in registered],
            "phase0_tools": [name for name in runtime.registry.names() if name not in registered],
        })
    return EXIT_OK


def cmd_status(args) -> int:
    host = _host_settings()
    with build_runtime(_settings(args), start_mcp=False, build_gateway=False) as runtime:
        registered = register_windows_tools(runtime.registry, host, runtime.artifacts)
        _print({
            "entry": "sovereign_twin.host",
            "host": host.redacted(),
            "host_tools": registered,
            "settings": runtime.settings.redacted(),
            "ledger": runtime.ledger.verify(),
            "tasks": [t.to_dict() for t in runtime.tasks.list()],
            "pending_approvals": [a.to_dict() for a in runtime.approvals.pending()],
            "recovery_open": [r.to_dict() for r in runtime.recovery.open_records()],
            "tools": runtime.registry.names(),
        })
    return EXIT_OK


def _prepare(runtime, host: HostSettings):
    """Register the tools, then put the classifier in front of the plain engine."""
    registered = register_windows_tools(runtime.registry, host, runtime.artifacts)
    if host.enabled:
        registered = registered + register_browser_tools(
            runtime.registry, data_dir=runtime.settings.data_dir,
            headless=runtime.settings.browser_headless,
            timeout_ms=runtime.settings.browser_timeout_ms,
            task_active=task_state_checker(runtime.tasks),
        )
    if registered:
        install_host_policy(runtime)
    return registered


def cmd_run(args) -> int:
    plan_hint = None
    if args.plan_file:
        plan_hint = json.loads(Path(args.plan_file).read_text(encoding="utf-8"))
    host = _host_settings(args)
    with build_runtime(_settings(args)) as runtime:
        _prepare(runtime, host)
        project = runtime.tasks.create_project(args.project or "host-project")
        task = runtime.tasks.create(project_id=project["project_id"], goal=args.goal,
                                    risk=args.risk or "medium")
        result = runtime.workflow.start(task.task_id, plan_hint=plan_hint)
        payload = result.to_dict()
        payload["task_id"] = task.task_id
        payload["project_id"] = project["project_id"]
        payload["host_tools"] = [name for name in runtime.registry.names()
                                 if name.startswith("host.")]
        _print(payload)
        return (EXIT_APPROVAL if result.interrupted
                else (EXIT_OK if result.status == "done" else EXIT_FAILED))


def cmd_resume(args) -> int:
    host = _host_settings(args)
    with build_runtime(_settings(args)) as runtime:
        _prepare(runtime, host)
        decision = {"approved": bool(args.approve), "decided_by": args.by,
                    "note": args.note or ""}
        result = runtime.workflow.resume(args.task_id, decision)
        payload = result.to_dict()
        if result.interrupted:
            payload["status"] = "interrupted_again"
        _print(payload)
        return (EXIT_APPROVAL if result.interrupted
                else (EXIT_OK if result.status == "done" else EXIT_FAILED))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sovereign-twin-host",
        description="Sovereign Twin 2.0 Windows Host Agent (Phase 1)",
    )
    parser.add_argument("--data-dir", help="override ST_DATA_DIR")
    parser.add_argument("--db", help="override ST_DB_PATH")
    parser.add_argument("--enabled", action="store_true",
                        help="run this command as if the host were enabled, without "
                             "setting an environment variable")
    sub = parser.add_subparsers(dest="command", required=True)

    tools = sub.add_parser("tools", help="the host tool set, and the Phase 0 set beside it")
    tools.add_argument("--enabled", action="store_true", default=argparse.SUPPRESS,
                       help="run as if the host were enabled")
    tools.set_defaults(func=cmd_tools)
    status = sub.add_parser("status", help="runtime and host state")
    status.add_argument("--enabled", action="store_true", default=argparse.SUPPRESS,
                        help="run as if the host were enabled")
    status.set_defaults(func=cmd_status)

    run = sub.add_parser("run", help="start a task through the workflow, with host tools")
    run.add_argument("--goal", required=True)
    run.add_argument("--project", default=None)
    run.add_argument("--risk", default="medium")
    run.add_argument("--plan-file", default=None)
    run.set_defaults(func=cmd_run)

    resume = sub.add_parser("resume", help="resume a paused workflow with an owner decision")
    resume.add_argument("--task-id", required=True)
    group = resume.add_mutually_exclusive_group(required=True)
    group.add_argument("--approve", action="store_true")
    group.add_argument("--deny", action="store_true")
    resume.add_argument("--by", default="owner")
    resume.add_argument("--note", default=None)
    resume.set_defaults(func=cmd_resume)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SovereignError as exc:
        print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, indent=2),
              file=sys.stderr)
        return EXIT_FAILED
