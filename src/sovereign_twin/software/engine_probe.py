"""A real OpenHands run against the kernel, with a scripted model.

What is real here: the OpenHands SDK, its LLM client, its tool schemas, its
action parsing, its observation handling and its conversation loop. What is not
real: the model. Replies come from a scripted endpoint on loopback
(`scripted_model`), because proving that an engine's actions land on the kernel
does not require paying a provider, and this project does not spend money.

The three runs below cover what the bridge promises beyond translation: a granted
action is executed by the kernel and its result comes back as an observation; a
tool the run was not granted never reaches the kernel; an action that needs an
approval pauses the run and names the approval; and a run that has spent its
budget stops and says which budget stopped it.

`tools/openhands_engine_probe.py` is the command-line wrapper around this.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ..app import build_runtime
from ..config import Settings
from .bridge import GovernedToolExecutor, RunBudget
from .openhands_backend import OpenHandsBackend, probe_environment
from .scripted_model import ScriptedModel, final_message, tool_call


def _settings(root: Path) -> Settings:
    env = {
        "ST_DATA_DIR": str(root / "data"),
        "ST_DB_PATH": str(root / "data" / "probe.db"),
        "ST_CHECKPOINT_PATH": str(root / "data" / "checkpoints.db"),
        "ST_ARTIFACTS_DIR": str(root / "artifacts"),
        "ST_OPENHANDS_WORKSPACE": str(root / "data" / "software"),
        "ST_PROVIDER_ORDER": "ollama",
        "ST_LOG_LEVEL": "CRITICAL",
        "ST_LOG_FORMAT": "json",
    }
    return Settings.from_env(env, root=root)


def _repo(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "README.md").write_bytes(b"hello from the repository\n")
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Esmail Azab",
         "-c", "user.email=eazab204@gmail.com", "add", "-A"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Esmail Azab",
         "-c", "user.email=eazab204@gmail.com", "commit", "-q", "-m", "first"],
        check=True,
    )
    return repo


def run_probe(workdir: Path) -> dict:
    root = workdir
    settings = _settings(root)
    repo = _repo(root)
    report: dict = {"python": sys.version.split()[0], "probe": probe_environment().to_dict(), "runs": []}

    runtime = build_runtime(settings, start_mcp=False)
    try:
        workspace = runtime.workspaces.open("probe", repo)
        created = runtime.tasks.create(project_id=runtime.tasks.create_project("probe")["project_id"],
                                       goal="engine probe")
        runtime.tasks.bind_workspace(created.task_id, workspace.workspace_id)
        task = runtime.tasks.get(created.task_id)

        backend = OpenHandsBackend(
            mode="local",
            workspace_dir=repo,
            model="openai/scripted",
            api_key=None,
            base_url="http://127.0.0.1:1/v1",  # replaced per run below
            max_iterations=6,
        )

        # -- run 1: an allowed tool, a refused tool, then the engine's answer ---
        with ScriptedModel([
            tool_call("call_read", "software.file_read", {"path": "README.md"}),
            tool_call("call_write", "software.file_write", {"path": "notes.txt", "text": "x\n"}),
            final_message("I read README.md. The write was refused."),
        ]) as model:
            backend.base_url = model.base_url
            bridge = GovernedToolExecutor(executor=runtime.executor,
                                          allowed_tools={"software.file_read"})
            result = backend.run_bounded_task(
                "Read README.md, then write notes.txt.", scope_dir=repo,
                bridge=bridge, task=task, registry=runtime.registry,
            )
            requests = len(model.requests)
        report["runs"].append({
            "name": "allowed then refused",
            "allowed_tools": sorted(bridge.allowed_tools),
            "model_requests": requests,
            "kernel_calls": result["kernel_calls"],
            "engine_events": result["engine_events"],
            "final_message": result["final_message"],
            "conversation_id": result["conversation_id"],
        })

        # -- run 2: an action that needs an approval pauses, it does not fail --
        with ScriptedModel([
            tool_call("call_cmd", "software.command_run", {"argv": ["python", "-c", "print(1)"]}),
            final_message("The command needs an approval."),
        ]) as model:
            backend.base_url = model.base_url
            bridge = GovernedToolExecutor(executor=runtime.executor,
                                          allowed_tools={"software.command_run"})
            result = backend.run_bounded_task(
                "Run a command.", scope_dir=repo, bridge=bridge, task=task,
                registry=runtime.registry,
            )
        report["runs"].append({
            "name": "approval pause",
            "allowed_tools": sorted(bridge.allowed_tools),
            "kernel_calls": result["kernel_calls"],
            "engine_events": result["engine_events"],
            "final_message": result["final_message"],
        })

        # -- run 3: the budget stops the run and names itself -------------------
        with ScriptedModel([
            tool_call("call_one", "software.file_read", {"path": "README.md"}),
            tool_call("call_two", "software.file_read", {"path": "README.md"}),
            final_message("I read it once; the second read was stopped."),
        ]) as model:
            backend.base_url = model.base_url
            bridge = GovernedToolExecutor(executor=runtime.executor,
                                          allowed_tools={"software.file_read"},
                                          budget=RunBudget(max_actions=1))
            result = backend.run_bounded_task(
                "Read README.md twice.", scope_dir=repo, bridge=bridge, task=task,
                registry=runtime.registry,
            )
        report["runs"].append({
            "name": "budget stop",
            "allowed_tools": sorted(bridge.allowed_tools),
            "kernel_calls": result["kernel_calls"],
            "engine_events": result["engine_events"],
            "final_message": result["final_message"],
        })

        report["ledger"] = [
            {
                "type": event.type,
                "tool": (event.payload or {}).get("tool"),
                "approval_id": (event.payload or {}).get("approval_id"),
            }
            for event in runtime.ledger.events(
                task_id=task.task_id,
                types=["tool.called", "operation.replayed", "approval.requested"],
            )
        ]
    finally:
        runtime.close()
    return report


def expectations(report: dict) -> list[tuple[str, bool, str]]:
    """What the run has to show for the bridge's claim to hold."""
    checks: list[tuple[str, bool, str]] = []
    runs = {run["name"]: run for run in report["runs"]}

    allowed = runs["allowed then refused"]
    read_call = next((c for c in allowed["kernel_calls"] if c["tool"] == "software.file_read"), None)
    write_call = next((c for c in allowed["kernel_calls"] if c["tool"] == "software.file_write"), None)
    observations = [e for e in allowed["engine_events"] if e.get("event") == "ObservationEvent"]
    errors = [e for e in allowed["engine_events"] if e.get("event") == "AgentErrorEvent"]

    checks.append(("the engine's granted action reached the kernel tool and ran",
                   bool(read_call and read_call["ok"]), json.dumps(read_call)))
    checks.append(("the kernel's answer came back to the engine as an observation",
                   any(o.get("tool") == "software.file_read" and o.get("ok") for o in observations),
                   json.dumps(observations)))
    checks.append(("a tool the run was not granted never reached the kernel",
                   write_call is None, json.dumps(write_call)))
    checks.append(("the engine was told, by name, that the ungranted tool was not available",
                   any("software.file_write" in (e.get("error") or "") for e in errors),
                   json.dumps(errors)))
    checks.append(("the engine finished its turn", bool(allowed["final_message"]), allowed["final_message"]))

    pause = runs["approval pause"]
    paused = next((c for c in pause["kernel_calls"] if c["tool"] == "software.command_run"), None)
    pause_observations = [e for e in pause["engine_events"] if e.get("paused_for_approval")]
    checks.append(("an action needing approval paused instead of failing",
                   bool(paused and paused.get("paused_for_approval")), json.dumps(paused)))
    checks.append(("the engine received the pause as an observation naming the approval",
                   bool(pause_observations), json.dumps(pause_observations)))

    budget = runs["budget stop"]
    stopped = [c for c in budget["kernel_calls"] if not c["ok"]]
    checks.append(("the budget stopped the second action and named itself",
                   bool(stopped) and "action budget" in (stopped[0].get("refusal") or ""),
                   json.dumps(stopped)))

    called = [entry for entry in report["ledger"] if entry["type"] == "tool.called"]
    replayed = [entry for entry in report["ledger"] if entry["type"] == "operation.replayed"]
    checks.append(("the kernel recorded the tool call it executed",
                   any(entry["tool"] == "software.file_read" for entry in called), json.dumps(called)))
    checks.append(("the repeated identical action was served from the operation record, not re-run",
                   bool(replayed), json.dumps(replayed)))
    checks.append(("an action that only paused was never recorded as executed",
                   not any(entry["tool"] == "software.command_run" for entry in called), json.dumps(called)))
    return checks


