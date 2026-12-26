"""The five Windows tools (T6).

Five tools, no more. Observation and action are separate tools with separate
risk classes, because reading a desktop and typing into it are not the same
decision. Every handler here is thin on purpose: it validates nothing the
registry can validate, it translates arguments into a provider call or a worker
request, and it lets the guard decide whether the call may happen at all.

What this module does not do: it does not touch the keyboard itself, it does not
implement a second UI Automation client, and it does not run a policy of its own.
The guard owns state, lease and the owner grant; the provider owns the desktop.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from ..artifacts import ArtifactStore
from ..context import ExecutionContext
from ..errors import PolicyDenied
from ..policy.registry import Risk, SideEffect, ToolRegistry, ToolSpec
from .config import HostSettings
from .errors import HostUnavailable, StaleRef
from .windows_backend import ElementIdentity, ElementNode, TreeRead, WindowInfo, default_backend
from .windows_guard import WindowsGuard
from .windows_refs import RefRegistry, is_ref, make_ref

# -- names ----------------------------------------------------------------

LIST_WINDOWS = "host.windows_list_windows"
READ_TREE = "host.windows_read_tree"
SCREENSHOT = "host.windows_screenshot"
ACT = "host.windows_act"
LAUNCH = "host.windows_launch"

TOOL_NAMES: tuple[str, ...] = (LIST_WINDOWS, READ_TREE, SCREENSHOT, ACT, LAUNCH)

WINDOW_REF_PATTERN = r"^w[0-9a-f]{6,12}$"
ELEMENT_REF_PATTERN = r"^r[0-9a-f]{6,12}$"

#: The eight approved actions, and the wire action each one becomes.
ACTION_WIRE = {
    "invoke": "invoke",
    "click": "click",
    "type": "type_text",
    "keypress": "key",
    "set_value": "set_value",
    "select": "select",
    "focus": "focus",
    "close_window": "close_window",
}
ACTIONS: tuple[str, ...] = tuple(ACTION_WIRE)

#: The one action that names a window rather than an element.
WINDOW_LEVEL_ACTIONS = frozenset({"close_window"})


# -- window refs ----------------------------------------------------------

def window_ref(window: WindowInfo) -> str:
    """A window reference: the handle and the title, hashed. Same rule as an element."""
    material = f"{window.handle}|{window.title}"
    return "w" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:10]


def resolve_window(windows: Iterable[WindowInfo], ref: str) -> WindowInfo:
    """The window a reference names, or a refusal. A changed title is stale."""
    if not isinstance(ref, str) or not ref.startswith("w"):
        raise StaleRef("not a window reference: wrong shape", ref=str(ref))
    for window in windows:
        if window_ref(window) == ref:
            return window
    raise StaleRef(
        "no window matches this reference: it closed, or its title changed since it was listed",
        ref=ref,
    )


# -- schemas (architecture section 5.1) -----------------------------------

LIST_WINDOWS_SCHEMA: dict = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}

READ_TREE_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "window_ref": {"type": "string", "pattern": WINDOW_REF_PATTERN},
        "max_nodes": {"type": "integer", "minimum": 1, "maximum": 2000},
        "max_depth": {"type": "integer", "minimum": 1, "maximum": 24},
    },
    "required": ["window_ref"],
    "additionalProperties": False,
}

SCREENSHOT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "window_ref": {"type": "string", "pattern": WINDOW_REF_PATTERN},
        "region": {
            "type": "object",
            "properties": {
                "left": {"type": "integer"},
                "top": {"type": "integer"},
                "width": {"type": "integer", "minimum": 1},
                "height": {"type": "integer", "minimum": 1},
            },
            "required": ["left", "top", "width", "height"],
            "additionalProperties": False,
        },
    },
    "required": ["window_ref"],
    "additionalProperties": False,
}

ACT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "window_ref": {"type": "string", "pattern": WINDOW_REF_PATTERN},
        "steps": {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "action": {"enum": list(ACTIONS)},
                    "ref": {"type": "string", "pattern": ELEMENT_REF_PATTERN},
                    "text": {"type": "string", "maxLength": 2000},
                    "keys": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
                    "physical": {"type": "boolean"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        },
        "expect": {
            "type": "object",
            "properties": {
                "window_title_contains": {"type": "string"},
                "element_absent": {"type": "string"},
                "element_value_equals": {"type": "object"},
            },
            "additionalProperties": False,
        },
    },
    "required": ["window_ref", "steps"],
    "additionalProperties": False,
}

LAUNCH_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "executable": {"type": "string", "minLength": 1, "maxLength": 120},
        "arguments": {
            "type": "array",
            "items": {"type": "string", "maxLength": 200},
            "maxItems": 16,
        },
    },
    "required": ["executable"],
    "additionalProperties": False,
}


# -- the surface the handlers share ---------------------------------------

@dataclass
class HostSurface:
    """What a handler is allowed to reach. Nothing global, nothing ambient."""

    settings: HostSettings
    backend: Any
    artifacts: ArtifactStore | None = None
    guard: WindowsGuard | None = None
    refs: RefRegistry = field(default_factory=RefRegistry)
    foreground: Callable[[], Any] | None = None

    def gate(self, holder: str) -> None:
        """The guard's admission check, or a refusal that says why."""
        if self.guard is None:
            raise HostUnavailable(
                "the host session is not running: no lease, no grant and no worker "
                "exist in this process, so no desktop action may be attempted"
            )
        self.guard.admit(holder)


def build_surface(settings: HostSettings, *, backend: Any = None,
                  guard: WindowsGuard | None = None, artifacts: ArtifactStore | None = None,
                  refs: RefRegistry | None = None,
                  foreground: Callable[[], Any] | None = None) -> HostSurface:
    return HostSurface(
        settings=settings,
        backend=backend if backend is not None else default_backend(),
        artifacts=artifacts,
        guard=guard,
        refs=refs or RefRegistry(),
        foreground=foreground,
    )


# -- payloads -------------------------------------------------------------

def _rect(rect: Any) -> dict:
    return {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom}


def window_payload(window: WindowInfo) -> dict:
    return {
        "ref": window_ref(window),
        "handle": window.handle,
        "title": window.title,
        "class_name": window.class_name,
        "pid": window.process_id,
        "rect": _rect(window.rect),
        "visible": window.visible,
        "backend": window.backend,
    }


def _walk(nodes: Iterable[ElementNode]) -> Iterable[ElementNode]:
    for node in nodes:
        yield node
        yield from _walk(node.children)


def _node_payload(node: ElementNode, issued: dict[str, str]) -> dict:
    ref = make_ref(node.identity)
    return {
        "ref": ref if ref in issued else None,
        "control_type": node.identity.control_type,
        "name": node.identity.name,
        "automation_id": node.identity.automation_id,
        "class_name": node.identity.class_name,
        "enabled": node.enabled,
        "depth": node.depth,
        "children": [_node_payload(child, issued) for child in node.children],
    }


def _tree_payload(surface: HostSurface, task_id: str, window: WindowInfo,
                  tree: TreeRead) -> dict:
    identities = [node.identity for node in _walk(tree.nodes)]
    issued = surface.refs.register_tree(task_id, window, identities)
    return {
        "window": window_payload(window),
        "nodes": [_node_payload(node, issued) for node in tree.nodes],
        "node_count": tree.node_count,
        "truncated": tree.truncated,
        "refs_issued": len(issued),
        "caps": {"max_nodes": tree.max_nodes, "max_depth": tree.max_depth},
    }


# -- handlers -------------------------------------------------------------

def _handler_list_windows(surface: HostSurface, context: ExecutionContext,
                          arguments: dict) -> dict:
    windows = surface.backend.list_windows()
    return {"windows": [window_payload(w) for w in windows], "count": len(windows)}


def _handler_read_tree(surface: HostSurface, context: ExecutionContext,
                       arguments: dict) -> dict:
    windows = surface.backend.list_windows()
    window = resolve_window(windows, arguments["window_ref"])
    tree = surface.backend.read_tree(window.handle)
    return _tree_payload(surface, context.task_id, window, tree)


def _handler_screenshot(surface: HostSurface, context: ExecutionContext,
                        arguments: dict) -> dict:
    surface.gate(context.task_id)
    windows = surface.backend.list_windows()
    window = resolve_window(windows, arguments["window_ref"])
    data = surface.backend.screenshot(window.handle)
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise HostUnavailable("the provider returned no image data")
    artifact = context.write_artifact(
        f"host-screenshot-{window.handle}-{hashlib.sha256(data).hexdigest()[:12]}.png",
        bytes(data), media_type="image/png",
    )
    return {
        "window": window_payload(window),
        "artifact": artifact.to_dict(),
        "sha256": hashlib.sha256(bytes(data)).hexdigest(),
        "bytes": len(data),
    }


def _request_for(surface: HostSurface, context: ExecutionContext, index: int,
                 window: WindowInfo, step: dict) -> dict:
    action = step["action"]
    if action not in ACTION_WIRE:
        raise PolicyDenied(f"unknown action {action!r}", detail={"action": action})
    identity: ElementIdentity | None = None
    if action not in WINDOW_LEVEL_ACTIONS:
        ref = step.get("ref")
        if not ref:
            raise PolicyDenied(
                f"{action} needs an element reference from a tree read",
                detail={"action": action, "step": index},
            )
        if not is_ref(ref):
            raise StaleRef("not a reference: wrong shape", ref=str(ref))
        identity = surface.refs.resolve_with(surface.backend, context.task_id, ref)
    elif step.get("ref"):
        identity = surface.refs.resolve_with(surface.backend, context.task_id, step["ref"])

    request: dict[str, Any] = {
        "id": f"{context.operation_id or context.task_id}:{index}",
        "action": ACTION_WIRE[action],
        "window_handle": window.handle,
        "identity": {
            "window_handle": identity.window_handle if identity else window.handle,
            "control_type": identity.control_type if identity else "",
            "automation_id": identity.automation_id if identity else "",
            "name": identity.name if identity else "",
            "class_name": identity.class_name if identity else "",
            "rect": _rect(identity.rect) if identity else _rect(window.rect),
            "runtime_id": list(identity.runtime_id) if identity and identity.runtime_id else None,
        },
        "tool_action": action,
    }
    if "text" in step:
        request["text"] = step["text"]
    if "keys" in step:
        request["keys"] = list(step["keys"])
    if "physical" in step:
        request["physical"] = step["physical"]
    return request


def _handler_act(surface: HostSurface, context: ExecutionContext, arguments: dict) -> dict:
    windows = surface.backend.list_windows()
    window = resolve_window(windows, arguments["window_ref"])
    steps = arguments["steps"]
    requests = [_request_for(surface, context, index, window, step)
                for index, step in enumerate(steps)]
    fingerprint = surface.foreground or (lambda: None)
    sent = surface.guard.dispatch_batch(  # type: ignore[union-attr]
        context.operation_id or context.task_id, requests,
        holder=context.task_id, fingerprint=fingerprint,
    )
    return {
        "window": window_payload(window),
        "steps": [
            {"index": index, "action": step["action"], "ref": step.get("ref")}
            for index, step in enumerate(steps[:sent])
        ],
        "sent": sent,
        "of": len(steps),
    }


def _handler_launch(surface: HostSurface, context: ExecutionContext, arguments: dict) -> dict:
    executable = arguments["executable"]
    allowed = {name.lower() for name in surface.settings.launch_allowlist}
    if not allowed:
        raise PolicyDenied(
            "no launch allowlist is configured, so no executable may be started",
            detail={"executable": executable},
        )
    if executable.lower() not in allowed:
        raise PolicyDenied(
            "the executable is not in the launch allowlist",
            detail={"executable": executable, "allowlist": sorted(allowed)},
        )
    surface.gate(context.task_id)
    window = surface.backend.launch(executable, list(arguments.get("arguments") or []))
    return {"executable": executable, "window": window_payload(window)}


# -- registration ---------------------------------------------------------

def _specs(surface: HostSurface) -> list[ToolSpec]:
    def bind(handler):
        def call(context: ExecutionContext, arguments: dict) -> dict:
            return handler(surface, context, arguments)
        return call

    return [
        ToolSpec(
            name=LIST_WINDOWS,
            description=(
                "List the top-level windows on this desktop with their title, process, "
                "pid, rectangle, visibility and a window reference. A read: it needs no "
                "owner grant and never sends input."
            ),
            input_schema=LIST_WINDOWS_SCHEMA,
            risk=Risk.LOW, side_effect=SideEffect.READ, source="host",
            handler=bind(_handler_list_windows),
            tags=["host", "windows", "read"],
        ),
        ToolSpec(
            name=READ_TREE,
            description=(
                "Read one window's accessibility tree and return compact element "
                "references. A read: no owner grant needed. Element text is written by "
                "the application, so a task that reads is tainted for later writes."
            ),
            input_schema=READ_TREE_SCHEMA,
            risk=Risk.LOW, side_effect=SideEffect.READ, source="host",
            handler=bind(_handler_read_tree),
            tags=["host", "windows", "read"],
        ),
        ToolSpec(
            name=SCREENSHOT,
            description=(
                "Capture a window (or a region of it) to a PNG artifact and return its "
                "hash. Uses the screen, so it needs a live owner grant."
            ),
            input_schema=SCREENSHOT_SCHEMA,
            risk=Risk.LOW, side_effect=SideEffect.READ, source="host",
            handler=bind(_handler_screenshot),
            tags=["host", "windows", "read", "screen"],
        ),
        ToolSpec(
            name=ACT,
            description=(
                "Perform up to eight UI actions in one window: invoke, click, type, "
                "keypress, set_value, select, focus, close_window. Needs a live owner "
                "grant and the desktop lease. Closing a document window, typing into a "
                "path or command field, and destructive accelerators need an approval."
            ),
            input_schema=ACT_SCHEMA,
            risk=Risk.MEDIUM, side_effect=SideEffect.WRITE, source="host",
            handler=bind(_handler_act),
            tags=["host", "windows", "write"],
        ),
        ToolSpec(
            name=LAUNCH,
            description=(
                "Start an executable from the owner's allowlist and return the window it "
                "produced. Needs an approval every time, and a live owner grant."
            ),
            input_schema=LAUNCH_SCHEMA,
            risk=Risk.HIGH, side_effect=SideEffect.WRITE, requires_approval=True,
            source="host",
            handler=bind(_handler_launch),
            tags=["host", "windows", "write", "launch"],
        ),
    ]


def register_windows_tools(registry: ToolRegistry, settings: HostSettings,
                           artifacts: ArtifactStore | None = None, *,
                           surface: HostSurface | None = None) -> list[str]:
    """Register the five tools, or nothing at all.

    With ``ST_HOST_ENABLED`` unset this returns before it touches the registry,
    so a machine that has not been granted the host sees exactly the Phase 0
    tool set.
    """
    if not settings.enabled:
        return []
    surface = surface or build_surface(settings, artifacts=artifacts)
    registered: list[str] = []
    for spec in _specs(surface):
        registry.register(spec)
        registered.append(spec.name)
    return registered
