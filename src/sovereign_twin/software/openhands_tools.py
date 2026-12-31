"""Kernel tools, offered to a real OpenHands conversation.

An engine decides what to do; the kernel decides whether it may happen. This
module is the seam: each kernel tool a run is granted becomes one SDK
`ToolDefinition`, its action schema is the kernel's own JSON schema, and its
executor is `GovernedToolExecutor`. The engine therefore cannot reach a tool by
name that the run was not granted, and every action it takes is a normal kernel
tool call with the kernel's policy, approval, ledger entry, verification and
receipt.

Nothing here imports the SDK at module import time: the SDK is an optional
extra, and the bridge must stay importable without it.
"""

from __future__ import annotations

from typing import Any

from ..errors import AdapterUnavailable
from .bridge import Action, GovernedToolExecutor, Observation


_JSON_TYPES = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _sdk():
    try:
        from openhands.sdk.tool import (  # noqa: F401
            Action as SdkAction,
            Observation as SdkObservation,
            ToolAnnotations,
            ToolDefinition,
            ToolExecutor,
            register_tool,
        )
    except Exception as exc:  # noqa: BLE001
        raise AdapterUnavailable(
            "the OpenHands SDK is not installed (pip install '.[openhands]'): "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    return {
        "Action": SdkAction,
        "Observation": SdkObservation,
        "ToolAnnotations": ToolAnnotations,
        "ToolDefinition": ToolDefinition,
        "ToolExecutor": ToolExecutor,
        "register_tool": register_tool,
    }


def _action_model(name: str, schema: dict | None):
    """Build an SDK Action whose fields are the kernel tool's own arguments.

    The engine sees the real argument names and descriptions, and the kernel
    validates them again on the way in. A field the schema does not mark required
    is optional here, so the engine is not forced to invent values.
    """
    from pydantic import Field, create_model

    sdk = _sdk()
    properties = (schema or {}).get("properties", {}) or {}
    required = set((schema or {}).get("required", []) or [])
    fields: dict[str, tuple[Any, Any]] = {}
    for key, spec in properties.items():
        spec = spec or {}
        python_type = _JSON_TYPES.get(spec.get("type"), str)
        fields[key] = (
            python_type,
            Field(
                default=... if key in required else None,
                description=spec.get("description", "") or "",
            ),
        )
    if not fields:
        # An SDK Action with no fields is legal; the kernel tool takes no
        # arguments and the engine still has to name it.
        fields["no_arguments"] = (bool | None, Field(default=None))
    return create_model(name, __base__=sdk["Action"], **fields)


def _observation_class():
    sdk = _sdk()

    class KernelObservation(sdk["Observation"]):
        """What the kernel returned, in the shape the engine reads."""

        tool: str = ""
        ok: bool = False
        payload: dict = {}
        refusal: str | None = None
        paused_for_approval: str | None = None

    return KernelObservation


_EXECUTOR_CLASS: type | None = None


def _kernel_executor_class():
    """The SDK's ToolExecutor, subclassed once, lazily.

    The SDK validates that a tool's executor is a `ToolExecutor` instance, so the
    bridge has to be wrapped in one. Importing the SDK at module import time
    would make the bridge depend on an optional extra, so the class is built the
    first time a run needs it.
    """
    global _EXECUTOR_CLASS
    if _EXECUTOR_CLASS is not None:
        return _EXECUTOR_CLASS
    sdk = _sdk()

    class KernelExecutor(sdk["ToolExecutor"]):
        """An SDK ToolExecutor that calls the governed bridge, never a tool directly."""

        def __init__(self, *, bridge: GovernedToolExecutor, task: Any, kernel_tool: str,
                     observation_class: type):
            self.bridge = bridge
            self.task = task
            self.kernel_tool = kernel_tool
            self.observation_class = observation_class
            self.calls: list[dict] = []

        def __call__(self, action, conversation=None):  # noqa: ANN001 - SDK protocol
            arguments = {
                key: value
                for key, value in action.model_dump(exclude_none=True).items()
                if key not in {"kind", "security_risk", "summary", "structured_output"}
            }
            observation = self.bridge.call(self.task, Action(self.kernel_tool, arguments))
            self.calls.append(
                {
                    "tool": self.kernel_tool,
                    "arguments": arguments,
                    "ok": observation.ok,
                    "refusal": observation.refusal,
                    "paused_for_approval": observation.paused_for_approval,
                }
            )
            return self._to_sdk(observation)

        def _to_sdk(self, observation: Observation):
            if observation.ok:
                return self.observation_class.from_text(
                    _render(observation.result),
                    tool=observation.tool,
                    ok=True,
                    payload=observation.result or {},
                )
            return self.observation_class.from_text(
                observation.refusal or "refused",
                is_error=True,
                tool=observation.tool,
                ok=False,
                refusal=observation.refusal,
                paused_for_approval=observation.paused_for_approval,
            )

    _EXECUTOR_CLASS = KernelExecutor
    return _EXECUTOR_CLASS


def _render(result: Any) -> str:
    import json

    try:
        return json.dumps(result, sort_keys=True, default=str)
    except Exception:  # noqa: BLE001
        return str(result)


def kernel_tool_definitions(*, registry, bridge: GovernedToolExecutor, task: Any,
                            allowed_tools: set[str]) -> list[Any]:
    """One SDK ToolDefinition per kernel tool this run was granted.

    The set is the intersection of what the kernel registers and what the run
    was allowed, so a run cannot be handed a tool the kernel does not have and
    cannot be handed one it was not granted.
    """
    sdk = _sdk()
    observation_class = _observation_class()
    definitions: list[Any] = []

    class KernelTool(sdk["ToolDefinition"]):
        @classmethod
        def create(cls, *args, **kwargs):  # pragma: no cover - instances are built here
            raise NotImplementedError("kernel tools are constructed, not created")

    for spec in registry.all():
        if spec.name not in allowed_tools:
            continue
        action_type = _action_model(
            "Kernel" + "".join(part.title() for part in spec.name.replace(".", "_").split("_")) + "Action",
            spec.input_schema,
        )
        tool_class = type(
            "Kernel" + "".join(part.title() for part in spec.name.replace(".", "_").split("_")),
            (KernelTool,),
            {"name": spec.name},
        )
        definitions.append(
            tool_class(
                description=spec.description,
                action_type=action_type,
                observation_type=observation_class,
                annotations=sdk["ToolAnnotations"](
                    title=spec.name,
                    readOnlyHint=spec.side_effect.value == "read" if hasattr(spec.side_effect, "value") else False,
                    destructiveHint=False,
                    idempotentHint=False,
                    openWorldHint=False,
                ),
                executor=_kernel_executor_class()(
                    bridge=bridge, task=task, kernel_tool=spec.name,
                    observation_class=observation_class,
                ),
            )
        )
    return definitions


def register_with_sdk(definitions: list[Any]) -> list[Any]:
    """Register the definitions and return the SDK tool specs an Agent takes."""
    sdk = _sdk()
    from openhands.sdk import Tool

    specs = []
    for definition in definitions:
        sdk["register_tool"](definition.name, definition)
        specs.append(Tool(name=definition.name, params={}))
    return specs
