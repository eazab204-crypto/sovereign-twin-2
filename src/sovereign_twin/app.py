"""Composition root.

One function builds the whole runtime. Everything above it is a client of this
object; nothing reaches around it. That is what makes "a single policy
enforcement boundary" true rather than aspirational.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .artifacts import ArtifactStore
from .config import Settings
from .execution.executor import ToolExecutor
from .execution.operations import OperationService
from .execution.receipts import ReceiptService
from .execution.recovery import RecoveryService
from .ledger import EventLedger
from .logging import configure_logging, get_logger
from .mcp_gateway.config import load_configs
from .mcp_gateway.gateway import MCPGateway
from .migrations import migrate
from .clock import iso
from .native_tools import register_native_tools
from .browser.tools import register_browser_tools, task_state_checker
from .policy.approvals import ApprovalService
from .policy.engine import PolicyEngine
from .software.policy import SoftwarePolicy
from .policy.registry import Risk, SideEffect, ToolRegistry, ToolSpec
from .providers.base import ModelProvider
from .providers.gateway import ModelGateway
from .providers.gemini import GeminiProvider
from .providers.groq import GroqProvider
from .providers.localtest import LocalTestProvider
from .providers.ollama import OllamaProvider
from .providers.openrouter import OpenRouterProvider
from .software.config import WorkspaceSettings
from .software.tools import (
    register_software_command_tools,
    register_software_shell_tool,
    register_software_destructive_tools,
    register_software_git_read_tools,
    register_software_read_tools,
    register_software_git_apply_tool,
    register_software_git_write_tools,
    register_software_test_tool,
    register_software_write_tools,
)
from .software.openhands_backend import OpenHandsBackend
from .software.workspace import WorkspaceService
from .store import Database
from .tasks import TaskService
from .workflow.graph import SovereignWorkflow
from .workflow.nodes import WorkflowNodes

log = get_logger(__name__)


@dataclass
class Runtime:
    settings: Settings
    db: Database
    ledger: EventLedger
    tasks: TaskService
    workspaces: WorkspaceService
    artifacts: ArtifactStore
    registry: ToolRegistry
    policy: PolicyEngine
    approvals: ApprovalService
    operations: OperationService
    recovery: RecoveryService
    receipts: ReceiptService
    executor: ToolExecutor
    gateway: ModelGateway | None
    mcp: MCPGateway | None
    openhands: OpenHandsBackend | None
    nodes: WorkflowNodes
    workflow: SovereignWorkflow
    mcp_servers: list[dict] = field(default_factory=list)
    host_tools: list[str] = field(default_factory=list)

    def close(self) -> None:
        if self.mcp is not None:
            self.mcp.stop()
        if self.gateway is not None:
            for provider in self.gateway.providers.values():
                closer = getattr(provider, "close", None)
                if callable(closer):
                    closer()
        self.workflow.close()
        self.db.close()

    def __enter__(self) -> "Runtime":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def describe(self) -> dict:
        return {
            "settings": self.settings.redacted(),
            "tools": [spec.to_dict() for spec in self.registry.all()],
            "mcp_servers": self.mcp_servers,
            "providers": self.gateway.describe() if self.gateway else None,
            "openhands": self.openhands.probe() if self.openhands else None,
        }


def _build_providers(settings: Settings) -> dict[str, ModelProvider]:
    providers: dict[str, ModelProvider] = {}
    if settings.gemini_api_key:
        providers["gemini"] = GeminiProvider(
            api_key=settings.gemini_api_key, model=settings.gemini_model,
            base_url=settings.gemini_base_url, timeout_s=settings.gemini_timeout_s,
        )
    if settings.openrouter_api_key:
        providers["openrouter"] = OpenRouterProvider(
            api_key=settings.openrouter_api_key, model=settings.openrouter_model,
            base_url=settings.openrouter_base_url, timeout_s=settings.gemini_timeout_s,
        )
    if settings.groq_api_key:
        providers["groq"] = GroqProvider(
            api_key=settings.groq_api_key, model=settings.groq_model,
            base_url=settings.groq_base_url, timeout_s=settings.gemini_timeout_s,
        )
    if settings.localtest_enabled:
        providers["localtest"] = LocalTestProvider(mode=settings.localtest_mode)
    providers["ollama"] = OllamaProvider(
        host=settings.ollama_host, model=settings.ollama_model, timeout_s=settings.ollama_timeout_s,
    )
    return providers


def _register_mcp_tools(registry: ToolRegistry, gateway: MCPGateway, configs) -> None:
    by_name = {c.name: c for c in configs}
    for entry in gateway.tools():
        server, tool = entry["server"], entry["name"]
        config = by_name[server]
        policy = config.policy_for(tool)
        risk = Risk(policy.risk)
        side_effect = SideEffect(policy.side_effect)
        requires = policy.requires_approval if policy.requires_approval is not None else risk.rank >= Risk.HIGH.rank

        def handler(_ctx, args, _server=server, _tool=tool):
            return gateway.call(_server, _tool, args)

        registry.register(ToolSpec(
            name=f"mcp.{server}.{tool}",
            description=entry["description"] or f"{tool} on MCP server {server}",
            input_schema=entry["input_schema"],
            risk=risk,
            side_effect=side_effect,
            requires_approval=requires,
            source=f"mcp:{server}",
            handler=handler,
            tags=["mcp", "untrusted_output"],
        ))


def build_runtime(settings: Settings | None = None, *, start_mcp: bool = True,
                  build_gateway: bool = True, host_surface: Any | None = None) -> Runtime:
    settings = settings or Settings.from_env()
    settings.ensure_directories()
    configure_logging(settings.log_level, json_output=settings.log_json)

    db = Database(settings.db_path)
    applied = migrate(db, now=iso())
    if applied:
        log.info("migrations.applied", versions=applied)

    ledger = EventLedger(db)
    tasks = TaskService(db, ledger)
    workspace_settings = WorkspaceSettings.from_env(base=settings.data_dir)
    workspaces = WorkspaceService(db, ledger, allowed_roots=workspace_settings.roots)
    artifacts = ArtifactStore(db, settings.artifacts_dir)
    registry = ToolRegistry(db)
    policy = SoftwarePolicy(registry, approvals_enabled=settings.approvals_enabled)
    approvals = ApprovalService(db, ledger)
    operations = OperationService(db, ledger)
    recovery = RecoveryService(db, ledger, operations)
    receipts = ReceiptService(db, ledger)
    executor = ToolExecutor(registry=registry, policy=policy, operations=operations, approvals=approvals,
                            ledger=ledger, tasks=tasks, artifacts=artifacts)

    gateway: ModelGateway | None = None
    if build_gateway:
        def on_model_event(type_: str, payload: dict) -> None:
            ledger.append(f"model.{type_}", actor="gateway", payload=payload)

        gateway = ModelGateway(_build_providers(settings), settings.provider_order, on_event=on_model_event)

    openhands = OpenHandsBackend(
        mode=settings.openhands_mode,
        workspace_dir=settings.openhands_workspace,
        model=settings.gemini_model,
        api_key=settings.gemini_api_key,
        remote_host=settings.openhands_host,
        remote_api_key=settings.openhands_api_key,
        # Read straight from the environment: the Phase 0 settings field list is
        # pinned by a test on purpose, so a new knob does not go in there.
        base_url=os.environ.get("ST_OPENHANDS_BASE_URL") or None,
        max_iterations=settings.openhands_max_iterations,
    )

    register_native_tools(
        registry, executor=executor, artifacts=artifacts, gateway=gateway, openhands=openhands,
        data_dir=settings.data_dir, browser_headless=settings.browser_headless,
        browser_timeout_ms=settings.browser_timeout_ms,
        allowed_software_root=settings.openhands_workspace,
    )

    # The browser surface is part of the runtime, not of one entry point: every
    # caller that builds a runtime gets the same five tools, through the same
    # registry, policy engine, approval gate and ledger as everything else.
    browser_tools = register_browser_tools(
        registry, data_dir=settings.data_dir, headless=settings.browser_headless,
        timeout_ms=settings.browser_timeout_ms, task_active=task_state_checker(tasks))

    register_software_read_tools(registry, workspaces=workspaces, tasks=tasks)
    register_software_write_tools(registry, workspaces=workspaces, tasks=tasks, ledger=ledger)
    register_software_destructive_tools(registry, workspaces=workspaces, tasks=tasks, ledger=ledger)
    register_software_git_read_tools(registry, workspaces=workspaces, tasks=tasks)
    register_software_test_tool(registry, workspaces=workspaces, tasks=tasks)
    register_software_git_write_tools(registry, workspaces=workspaces, tasks=tasks, ledger=ledger)
    register_software_git_apply_tool(registry, workspaces=workspaces, tasks=tasks, ledger=ledger)
    register_software_command_tools(registry, workspaces=workspaces, tasks=tasks)
    register_software_shell_tool(registry, workspaces=workspaces, tasks=tasks,
                                  enabled=workspace_settings.shell_enabled)

    # The host tools belong to the runtime on Windows, the same way the browser
    # surface does. They are still gated twice: the platform has to be Windows,
    # and the owner has to have enabled the host. A caller may hand in a surface
    # (tests, embedding), which is the only way the gate opens on another
    # platform, so a Linux suite can prove the wiring without a desktop.
    host_tools: list[str] = []
    if host_surface is not None or sys.platform == "win32":
        from .host.config import HostSettings
        from .host.windows_tools import register_windows_tools

        host_settings = HostSettings.from_env()
        if host_settings.enabled:
            try:
                host_tools = register_windows_tools(
                    registry, host_settings, artifacts, surface=host_surface,
                )
            except Exception as exc:  # noqa: BLE001 - a host that cannot start is not a runtime that cannot start
                ledger.append("host.tools_unavailable", actor="kernel",
                              payload={"error": f"{type(exc).__name__}: {exc}"})

    mcp: MCPGateway | None = None
    mcp_servers: list[dict] = []
    configs = load_configs(settings.mcp_config_path) if settings.mcp_config_path else []
    if configs and start_mcp:
        mcp = MCPGateway(configs, tool_timeout_s=settings.mcp_tool_timeout_s)
        statuses = mcp.start()
        mcp_servers = [s.to_dict() for s in statuses]
        for status in statuses:
            db.execute(
                "INSERT OR REPLACE INTO mcp_servers (server_id, name, transport, config, status, last_health,"
                " registered_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (f"srv-{status.name}", status.name, status.transport, json.dumps({"tools": status.tools}),
                 status.status, iso(), iso()),
            )
            ledger.append("mcp.server_registered" if status.status == "ready" else "mcp.server_failed",
                          actor="kernel",
                          payload={"server": status.name, "status": status.status,
                                   "tools": [t["name"] for t in status.tools], "error": status.error})
        _register_mcp_tools(registry, mcp, configs)

    nodes = WorkflowNodes(tasks=tasks, registry=registry, policy=policy, executor=executor,
                          operations=operations, approvals=approvals, ledger=ledger, gateway=gateway,
                          receipts=receipts)
    workflow = SovereignWorkflow(nodes=nodes, tasks=tasks, checkpoint_path=settings.checkpoint_path)

    nodes.workspaces = workspaces

    runtime = Runtime(
        settings=settings, db=db, ledger=ledger, tasks=tasks, workspaces=workspaces, artifacts=artifacts, registry=registry,
        policy=policy, approvals=approvals, operations=operations, recovery=recovery, receipts=receipts,
        executor=executor, gateway=gateway, mcp=mcp, openhands=openhands, nodes=nodes, workflow=workflow,
        mcp_servers=mcp_servers, host_tools=host_tools,
    )

    if host_tools:
        # The classifier is not a second engine: it is the same engine with the
        # arguments inspected, installed on every path that evaluates policy, so
        # the workflow and the executor cannot disagree about a sensitive call.
        from .host.policy import install_host_policy

        install_host_policy(runtime)

    return runtime
