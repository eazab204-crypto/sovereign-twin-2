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
    def run_bounded_task(self, instruction: str, *, scope_dir: str | Path | None = None) -> dict:
        probe = probe_environment()
        if not probe.available:
            raise AdapterUnavailable(probe.detail)
        if not self.api_key:
            raise AdapterUnavailable("OpenHands needs a model credential; set ST_GEMINI_API_KEY")

        scope = Path(scope_dir or self.workspace_dir).resolve()
        scope.mkdir(parents=True, exist_ok=True)
        before = _snapshot(scope)

        from pydantic import SecretStr
        from openhands.sdk import Agent, Conversation, LLM

        llm = LLM(model=f"gemini/{self.model}", api_key=SecretStr(self.api_key),
                  usage_id="sovereign-twin", num_retries=2)
        tools = _default_tools()
        agent = Agent(llm=llm, tools=tools)
        workspace = self._workspace(scope)

        started = time.monotonic()
        conversation = Conversation(agent=agent, workspace=workspace,
                                    max_iteration_per_run=self.max_iterations,
                                    delete_on_close=False)
        try:
            conversation.send_message(instruction)
            conversation.run()
        finally:
            duration = (time.monotonic() - started) * 1000

        after = _snapshot(scope)
        created = sorted(set(after) - set(before))
        modified = sorted(k for k in before if k in after and before[k] != after[k])
        final = _final_response(conversation)
        return {
            "mode": self.mode,
            "scope": str(scope),
            "duration_ms": round(duration, 1),
            "created_files": created,
            "modified_files": modified,
            "files": {name: after[name] for name in created[:20]},
            "final_message": final[:2000],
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


def _default_tools() -> list[Any]:
    """Resolve the standard tool set through upstream, not by hand."""
    try:
        from openhands.tools.preset.default import get_default_tools
        return get_default_tools()
    except Exception:  # noqa: BLE001 - openhands-tools may not be installed
        from openhands.sdk import Tool
        return [Tool(name="terminal"), Tool(name="file_editor")]


def _snapshot(root: Path) -> dict[str, str]:
    import hashlib
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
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
