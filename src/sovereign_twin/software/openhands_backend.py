"""OpenHands SDK adapter.

Two execution modes, one interface:

* `local`  - `LocalWorkspace`: the agent runs directly on this machine as the
             current OS user. This is the configured default. It is not a
             sandbox: the boundary is the OS account.
* `remote` - `RemoteWorkspace`: the agent runs inside an OpenHands agent-server
             container. Use this when isolation matters more than setup cost.

The adapter refuses to invent a mode. If the SDK is missing, the Python is too
old for it (upstream requires 3.12+) or the remote endpoint is not answering, it
raises `AdapterUnavailable` with the probe evidence instead of pretending.

Whatever the mode, the tool that wraps this adapter is registered as high risk
and requires an owner approval, so direct mode is never unsupervised mode.
"""

from __future__ import annotations

import os
import platform
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import AdapterUnavailable

LOCAL = "local"
REMOTE = "remote"
MODES = (LOCAL, REMOTE)


@dataclass
class ProbeResult:
    available: bool
    python: str
    python_ok: bool
    sdk_version: str | None
    modes: list[str]
    detail: str
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "python": self.python,
            "python_ok": self.python_ok,
            "sdk_version": self.sdk_version,
            "modes": self.modes,
            "detail": self.detail,
            "platform": platform.platform(),
            **self.extra,
        }


def probe_environment() -> ProbeResult:
    """Report what is actually installed, without importing anything heavy."""
    python_ok = sys.version_info >= (3, 12)
    version = None
    detail = ""
    try:
        from importlib.metadata import version as pkg_version
        version = pkg_version("openhands-sdk")
    except Exception:  # noqa: BLE001
        detail = "openhands-sdk is not installed (pip install '.[openhands]')"
    if version and not python_ok:
        detail = f"openhands-sdk {version} requires Python >= 3.12; this interpreter is {sys.version.split()[0]}"
    elif version:
        detail = f"openhands-sdk {version} importable on Python {sys.version.split()[0]}"
    return ProbeResult(
        available=bool(version) and python_ok,
        python=sys.version.split()[0],
        python_ok=python_ok,
        sdk_version=version,
        modes=list(MODES),
        detail=detail,
        extra={"docker_available": _docker_available()},
    )


def _docker_available() -> bool:
    if os.name != "posix":
        return False
    for candidate in ("/var/run/docker.sock",):
        if Path(candidate).exists():
            return True
    return False


class OpenHandsBackend:
    def __init__(
        self,
        *,
        mode: str = LOCAL,
        workspace_dir: str | Path,
        model: str,
        api_key: str | None,
        remote_host: str | None = None,
        remote_api_key: str | None = None,
        base_url: str | None = None,
        max_iterations: int = 30,
        timeout_s: float = 600.0,
    ):
        if mode not in MODES:
            raise AdapterUnavailable(f"unknown OpenHands mode: {mode}; expected one of {MODES}")
        self.mode = mode
        self.workspace_dir = Path(workspace_dir)
        self.model = model
        self.api_key = api_key
        self.remote_host = remote_host
        self.remote_api_key = remote_api_key
        # A base URL lets the engine talk to any OpenAI-compatible endpoint,
        # including a loopback one, so an engine run never requires a paid
        # provider to prove what the kernel does with the engine's actions.
        self.base_url = base_url
        self.max_iterations = max_iterations
        self.timeout_s = timeout_s

    # -- capability --------------------------------------------------------
    def probe(self) -> dict:
        probe = probe_environment().to_dict()
        probe["mode"] = self.mode
        probe["workspace"] = str(self.workspace_dir)
        if self.mode == REMOTE:
            probe["remote_host"] = self.remote_host
            probe["remote_reachable"] = self._remote_reachable()
        return probe

    def _remote_reachable(self) -> bool:
        if not self.remote_host:
            return False
        try:
            import httpx
            response = httpx.get(self.remote_host, timeout=5.0)
            return response.status_code < 500
        except Exception:  # noqa: BLE001
            return False

    # -- execution ---------------------------------------------------------
    def run_bounded_task(
        self,
        instruction: str,
        *,
        scope_dir: str | Path | None = None,
        bridge=None,
        task=None,
        registry=None,
        allowed_tools: set[str] | None = None,
    ) -> dict:
        """Run one instruction on the engine, with every action going through the kernel.

        The engine gets exactly the kernel tools this run was granted, and
        nothing else: no upstream terminal, no upstream editor, no ungoverned
        path. A run without a governed bridge is refused rather than run
        unsupervised.
        """
        probe = probe_environment()
        if not probe.available:
            raise AdapterUnavailable(probe.detail)
        if bridge is None or task is None or registry is None:
            raise AdapterUnavailable(
                "the engine runs only through the governed bridge: pass the run's "
                "GovernedToolExecutor, its task and the kernel registry"
            )
        if not self.api_key and not self.base_url:
            raise AdapterUnavailable(
                "OpenHands needs a model credential or a base URL; set ST_OPENHANDS_API_KEY "
                "or ST_OPENHANDS_BASE_URL"
            )

        scope = Path(scope_dir or self.workspace_dir).resolve()
        scope.mkdir(parents=True, exist_ok=True)
        before = _snapshot(scope)

        from openhands.sdk import Agent, Conversation

        from .openhands_llm import build_llm
        from .openhands_tools import kernel_tool_definitions, register_with_sdk

        granted = set(allowed_tools if allowed_tools is not None else bridge.allowed_tools)
        definitions = kernel_tool_definitions(
            registry=registry, bridge=bridge, task=task, allowed_tools=granted
        )
        if not definitions:
            raise AdapterUnavailable(
                "this run was granted no kernel tool the registry knows, so the engine "
                "would have nothing governed to call"
            )
        specs = register_with_sdk(definitions)

        # A bare model name is a Gemini model, which is what the settings hold;
        # an explicit provider prefix (openai/..., ollama/...) is left alone.
        model_name = self.model if "/" in self.model else f"gemini/{self.model}"
        # The guarded LLM strips prompt_cache_key for providers that reject it
        # (Groq answers 400 for it, because Groq's model ids begin with openai/).
        llm = build_llm(
            model=model_name,
            api_key=self.api_key,
            base_url=self.base_url,
            usage_id="sovereign-twin",
            num_retries=2,
        )
        # include_default_tools=[] is load-bearing: the upstream default set is a
        # second, ungoverned path to the same machine.
        agent = Agent(llm=llm, tools=specs, include_default_tools=[])
        workspace = self._workspace(scope)

        # perf_counter for the same reason as software.commands: on Windows the
        # monotonic clock is the 15.6 ms system tick.
        started = time.perf_counter()
        conversation = Conversation(
            agent=agent,
            workspace=workspace,
            max_iteration_per_run=self.max_iterations,
            delete_on_close=False,
        )
        try:
            conversation.send_message(instruction)
            conversation.run()
        finally:
            duration = (time.perf_counter() - started) * 1000

        after = _snapshot(scope)
        created = sorted(set(after) - set(before))
        modified = sorted(k for k in before if k in after and before[k] != after[k])
        calls: list[dict] = []
        for definition in definitions:
            calls.extend(getattr(definition.executor, "calls", []))
        return {
            "mode": self.mode,
            "scope": str(scope),
            "governed": True,
            "model": model_name,
            "model_endpoint": self.base_url or "provider default",
            "tools_granted": sorted(granted),
            "tools_offered": sorted(definition.name for definition in definitions),
            "kernel_calls": calls,
            "engine_events": _engine_events(conversation),
            "duration_ms": round(duration, 1),
            "created_files": created,
            "modified_files": modified,
            "files": {name: after[name] for name in created[:20]},
            "final_message": _final_response(conversation)[:2000],
            "conversation_id": str(getattr(conversation, "conversation_id", "")),
            "events": _event_count(conversation),
        }

    def _workspace(self, scope: Path):
        if self.mode == LOCAL:
            from openhands.sdk import LocalWorkspace
            return LocalWorkspace(working_dir=str(scope))
        from openhands.sdk import RemoteWorkspace
        if not self.remote_host:
            raise AdapterUnavailable("remote mode needs ST_OPENHANDS_HOST pointing at an agent-server")
        if not self._remote_reachable():
            raise AdapterUnavailable(f"agent-server not reachable at {self.remote_host}")
        return RemoteWorkspace(host=self.remote_host, api_key=self.remote_api_key, working_dir=str(scope))


def _snapshot(root: Path) -> dict[str, str]:
    import hashlib
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _engine_events(conversation: Any) -> list[dict]:
    """What the engine did, in order, in the shape a record can hold."""
    out: list[dict] = []
    try:
        events = list(conversation.state.events)
    except Exception:  # noqa: BLE001
        return out
    for event in events:
        kind = type(event).__name__
        entry: dict[str, Any] = {"event": kind}
        if kind == "ActionEvent":
            entry["tool"] = getattr(event, "tool_name", "")
            action = getattr(event, "action", None)
            if action is not None and hasattr(action, "model_dump"):
                entry["arguments"] = {
                    key: value for key, value in action.model_dump(exclude_none=True).items()
                    if key not in {"kind", "security_risk", "summary", "structured_output"}
                }
        elif kind == "ObservationEvent":
            entry["tool"] = getattr(event, "tool_name", "")
            observation = getattr(event, "observation", None)
            entry["ok"] = not bool(getattr(observation, "is_error", False))
            if observation is not None and getattr(observation, "refusal", None):
                entry["refusal"] = observation.refusal
            if observation is not None and getattr(observation, "paused_for_approval", None):
                entry["paused_for_approval"] = observation.paused_for_approval
        elif kind == "AgentErrorEvent":
            entry["error"] = str(getattr(event, "error", ""))[:400]
        elif kind == "MessageEvent":
            entry["final"] = True
        out.append(entry)
    return out


def _final_response(conversation: Any) -> str:
    try:
        from openhands.sdk.conversation.response_utils import get_agent_final_response
        return get_agent_final_response(conversation.state.events) or ""
    except Exception:  # noqa: BLE001
        return ""


def _event_count(conversation: Any) -> int:
    try:
        return len(list(conversation.state.events))
    except Exception:  # noqa: BLE001
        return 0
