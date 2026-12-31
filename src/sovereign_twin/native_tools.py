"""The tools the kernel registers itself.

Everything here is a thin handler around an upstream engine or around the
artifact store. No handler contains business logic that belongs to an engine:
the browser handler calls Playwright, the software handler calls OpenHands, the
model handler calls the provider gateway.
"""

from __future__ import annotations

import json
from pathlib import Path

from .artifacts import ArtifactStore
from .browser.playwright_engine import extract_page
from .context import ExecutionContext
from .errors import SovereignError
from .execution.executor import ToolExecutor
from .policy.registry import Risk, SideEffect, ToolRegistry, ToolSpec
from .providers.base import ChatRequest, Message
from .providers.gateway import ModelGateway
from .software.bridge import GovernedToolExecutor
from .software.openhands_backend import OpenHandsBackend

WRITE_TEXT_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 1, "maxLength": 120},
        "text": {"type": "string"},
    },
    "required": ["name", "text"],
    "additionalProperties": False,
}

MODEL_COMPLETE_SCHEMA = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string", "minLength": 1},
        "system": {"type": "string"},
        "max_output_tokens": {"type": "integer", "minimum": 1, "maximum": 4096},
    },
    "required": ["prompt"],
    "additionalProperties": False,
}

BROWSER_EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "url": {"type": "string", "pattern": "^https?://"},
        "selector": {"type": "string", "minLength": 1},
        "screenshot": {"type": "boolean"},
    },
    "required": ["url", "selector"],
    "additionalProperties": False,
}

OPENHANDS_SCHEMA = {
    "type": "object",
    "properties": {
        "instruction": {"type": "string", "minLength": 8, "maxLength": 4000},
        "scope": {"type": "string"},
    },
    "required": ["instruction"],
    "additionalProperties": False,
}

RECORD_EFFECT_SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "string", "minLength": 1}},
    "required": ["value"],
    "additionalProperties": False,
}


#: What an engine run may reach. The engine proposes; every one of these is a
#: kernel tool with its own risk, approval rule, receipt and verifier. The list is
#: deliberately the read/edit/git/test surface and not the whole registry: an
#: engine does not need to delete files, run commands or write artifacts.
ENGINE_TOOLS = frozenset({
    "software.file_list",
    "software.file_read",
    "software.file_meta",
    "software.file_search",
    "software.repo_map",
    "software.file_write",
    "software.file_edit",
    "software.file_patch",
    "software.git_status",
    "software.git_diff",
    "software.test_run",
})


def register_native_tools(
    registry: ToolRegistry,
    *,
    executor: ToolExecutor,
    artifacts: ArtifactStore,
    gateway: ModelGateway | None,
    openhands: OpenHandsBackend | None,
    data_dir: Path,
    browser_headless: bool,
    browser_timeout_ms: int,
    allowed_software_root: Path | None = None,
) -> None:
    # -- artifacts ---------------------------------------------------------
    def write_text(ctx: ExecutionContext, args: dict) -> dict:
        artifact = ctx.write_artifact(args["name"], args["text"].encode("utf-8"), "text/plain")
        return {"artifacts": [artifact.to_dict()], "sha256": artifact.sha256, "bytes": artifact.byte_size}

    def verify_artifact(_ctx: ExecutionContext, _args: dict, result: dict) -> dict:
        checks = [artifacts.verify(a["artifact_id"]) for a in result.get("artifacts", [])]
        return {"ok": all(c.get("ok") for c in checks) and bool(checks), "checks": checks}

    registry.register(ToolSpec(
        name="artifact.write_text",
        description="Write a UTF-8 text artifact and record its SHA-256. Harmless and reversible.",
        input_schema=WRITE_TEXT_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.WRITE,
        handler=write_text,
        verifier=verify_artifact,
        tags=["artifact"],
    ))

    # -- model -------------------------------------------------------------
    def model_complete(_ctx: ExecutionContext, args: dict) -> dict:
        if gateway is None:
            raise SovereignError("no model gateway is configured")
        response = gateway.complete(ChatRequest(
            messages=[Message("system", args.get("system", "You are a concise assistant.")),
                      Message("user", args["prompt"])],
            max_output_tokens=args.get("max_output_tokens", 256),
        ))
        return {"text": response.text, "provider": response.provider, "model": response.model,
                "fallback_used": response.fallback_used, "route": response.route,
                "latency_ms": round(response.latency_ms, 1), "usage": response.usage}

    registry.register(ToolSpec(
        name="model.complete",
        description="Ask the configured model provider one question and return its answer.",
        input_schema=MODEL_COMPLETE_SCHEMA,
        risk=Risk.LOW,
        side_effect=SideEffect.READ,
        handler=model_complete,
        tags=["model"],
    ))

    # -- browser -----------------------------------------------------------
    def browser_extract(ctx: ExecutionContext, args: dict) -> dict:
        page = extract_page(args["url"], args["selector"], headless=browser_headless,
                            timeout_ms=browser_timeout_ms, screenshot=bool(args.get("screenshot", True)))
        out = page.to_dict()
        out.pop("screenshot_bytes", None)
        if page.screenshot:
            artifact = ctx.write_artifact("browser-screenshot.png", page.screenshot, "image/png")
            out["artifacts"] = [artifact.to_dict()]
        return out

    def verify_browser(_ctx: ExecutionContext, _args: dict, result: dict) -> dict:
        has_text = bool(str(result.get("text", "")).strip())
        checks = [{"check": "page_text_present", "ok": has_text}]
        for artifact in result.get("artifacts", []):
            checks.append({"check": "screenshot_hash", "ok": bool(artifacts.verify(artifact["artifact_id"]).get("ok"))})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="browser.extract",
        description="Open a page with Playwright, read the text of one CSS selector, and capture a screenshot.",
        input_schema=BROWSER_EXTRACT_SCHEMA,
        risk=Risk.MEDIUM,
        side_effect=SideEffect.READ,
        handler=browser_extract,
        verifier=verify_browser,
        tags=["browser", "untrusted_output"],
    ))

    # -- software engineering ----------------------------------------------
    def openhands_task(ctx: ExecutionContext, args: dict) -> dict:
        if openhands is None:
            raise SovereignError("the software engineering backend is not configured")
        scope = Path(args.get("scope") or (Path(openhands.workspace_dir) / ctx.task_id))
        if allowed_software_root is not None:
            resolved = scope.resolve()
            root = Path(allowed_software_root).resolve()
            if root not in resolved.parents and resolved != root:
                raise SovereignError(f"software scope {resolved} is outside the allowed root {root}")
        # The engine's actions land on the kernel through this bridge and nowhere
        # else: it is handed the kernel's own tools, and the upstream default
        # tool set is never offered.
        bridge = GovernedToolExecutor(executor=executor, allowed_tools=set(ENGINE_TOOLS))
        return openhands.run_bounded_task(
            args["instruction"], scope_dir=scope, bridge=bridge, task=ctx.task, registry=registry
        )

    def verify_openhands(_ctx: ExecutionContext, _args: dict, result: dict) -> dict:
        scope = Path(result["scope"])
        checks = [
            {"check": "scope_exists", "ok": scope.exists()},
            {"check": "run_was_governed", "ok": bool(result.get("governed"))},
            {"check": "no_unoffered_tool", "ok": set(result.get("tools_offered", [])) <= set(ENGINE_TOOLS)},
        ]
        for name in result.get("created_files", [])[:5]:
            path = scope / name
            checks.append({"check": f"created:{name}", "ok": path.exists()})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    registry.register(ToolSpec(
        name="software.openhands_task",
        description="Run a bounded software engineering task through the OpenHands SDK in a scoped directory.",
        input_schema=OPENHANDS_SCHEMA,
        risk=Risk.HIGH,
        side_effect=SideEffect.IRREVERSIBLE,
        requires_approval=True,
        handler=openhands_task,
        verifier=verify_openhands,
        tags=["software"],
    ))

    # -- crash-simulation helper ------------------------------------------
    effects_path = Path(data_dir) / "effects.log"

    def record_effect(_ctx: ExecutionContext, args: dict) -> dict:
        effects_path.parent.mkdir(parents=True, exist_ok=True)
        with effects_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"value": args["value"]}, sort_keys=True) + "\n")
        lines = effects_path.read_text(encoding="utf-8").strip().splitlines()
        return {"value": args["value"], "path": str(effects_path), "total_lines": len(lines)}

    def verify_effect(_ctx: ExecutionContext, args: dict, _result: dict) -> dict:
        text = effects_path.read_text(encoding="utf-8") if effects_path.exists() else ""
        occurrences = sum(1 for line in text.splitlines() if json.loads(line)["value"] == args["value"])
        return {"ok": occurrences == 1, "occurrences": occurrences}

    registry.register(ToolSpec(
        name="demo.record_effect",
        description="Append one line to the effects log. Stands in for an irreversible external effect.",
        input_schema=RECORD_EFFECT_SCHEMA,
        risk=Risk.HIGH,
        side_effect=SideEffect.IRREVERSIBLE,
        requires_approval=True,
        handler=record_effect,
        verifier=verify_effect,
        tags=["demo"],
    ))
