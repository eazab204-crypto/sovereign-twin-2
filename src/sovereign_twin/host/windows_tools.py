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
from ..processes import ProcessGone
from ..policy.registry import Risk, SideEffect, ToolRegistry, ToolSpec
from .config import HostSettings
from . import integrity
from .errors import AccessDeniedByIntegrity, HostUnavailable, StaleRef
from .process_registry import PROCESS, PROCESS_REF_PATTERN, ManagedProcess, ProcessRegistry
from .windows_backend import ElementIdentity, ElementNode, TreeRead, WindowInfo, default_backend
from .windows_guard import WindowsGuard
from .windows_refs import REF_HEX_LENGTH, RefRegistry, is_ref, make_ref, ref_material

# -- names ----------------------------------------------------------------

LIST_WINDOWS = "host.windows_list_windows"
READ_TREE = "host.windows_read_tree"
SCREENSHOT = "host.windows_screenshot"
ACT = "host.windows_act"
LAUNCH = "host.windows_launch"
PROCESS = PROCESS  # the record module owns the name; re-exported here

TOOL_NAMES: tuple[str, ...] = (LIST_WINDOWS, READ_TREE, SCREENSHOT, ACT, LAUNCH, PROCESS)

#: The patterns are built from the lengths the implementation actually issues, so
#: a schema can never refuse a reference the host itself handed out. The design
#: document's {6,12} was a guess at the hash length; the real element reference is
#: "r" plus REF_HEX_LENGTH hex characters, and the sixth native run showed what a
#: schema that disagrees with the implementation costs.
WINDOW_HEX_LENGTH = 10
WINDOW_REF_PATTERN = rf"^w[0-9a-f]{{{WINDOW_HEX_LENGTH}}}$"
ELEMENT_REF_PATTERN = rf"^r[0-9a-f]{{{REF_HEX_LENGTH}}}$"

#: The eleven approved actions, and the wire action each one becomes. The three
#: window-state actions change nothing inside the application: they are the same
#: window the user can move, and each one is verified by reading the state back
#: from the window rather than by trusting the call that set it.
ACTION_WIRE = {
    "invoke": "invoke",
    "click": "click",
    "type": "type_text",
    "keypress": "key",
    "set_value": "set_value",
    "select": "select",
    "focus": "focus",
    "close_window": "close_window",
    "minimize": "minimize",
    "maximize": "maximize",
    "restore": "restore",
}
ACTIONS: tuple[str, ...] = tuple(ACTION_WIRE)

#: The actions that name a window rather than an element.
WINDOW_LEVEL_ACTIONS = frozenset({"close_window", "minimize", "maximize", "restore"})

#: The window-state actions, and the state each one must leave behind.
WINDOW_STATE_ACTIONS = {"minimize": "minimized", "maximize": "maximized", "restore": "restored"}


# -- window refs ----------------------------------------------------------

def window_ref(window: WindowInfo) -> str:
    """A window reference: the handle and the title, hashed. Same rule as an element."""
    material = f"{window.handle}|{window.title}"
    return "w" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:WINDOW_HEX_LENGTH]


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
                # A map of element name to expected value. The key may be "Name" or
            # "ControlType:Name", because a label and its control share a name.
            "element_value_equals": {"type": "object"},
                "window_absent": {"type": "boolean"},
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


PROCESS_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "action": {"enum": ["inspect", "terminate"]},
        "process_ref": {"type": "string", "pattern": PROCESS_REF_PATTERN},
    },
    "required": ["action", "process_ref"],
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
    processes: ProcessRegistry = field(default_factory=ProcessRegistry)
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
                  processes: ProcessRegistry | None = None,
                  foreground: Callable[[], Any] | None = None) -> HostSurface:
    return HostSurface(
        settings=settings,
        backend=backend if backend is not None else default_backend(),
        artifacts=artifacts,
        guard=guard,
        refs=refs or RefRegistry(),
        processes=processes or ProcessRegistry(),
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


def _node_payload(node: ElementNode, issued: dict[str, str],
                  refusals: dict[str, str]) -> dict:
    ref = make_ref(node.identity)
    return {
        "ref": ref if ref in issued else None,
        # Why there is no reference, so a failure says the cause instead of only
        # reporting the absence.
        "ref_refusal": None if ref in issued else refusals.get(ref),
        "control_type": node.identity.control_type,
        "name": node.identity.name,
        "automation_id": node.identity.automation_id,
        "class_name": node.identity.class_name,
        "enabled": node.enabled,
        "depth": node.depth,
        "children": [_node_payload(child, issued, refusals) for child in node.children],
    }


def _tree_payload(surface: HostSurface, task_id: str, window: WindowInfo,
                  tree: TreeRead) -> dict:
    identities = [node.identity for node in _walk(tree.nodes)]
    issued = surface.refs.register_tree(task_id, window, identities)
    refusals = {
        make_ref(identity): surface.refs.refusal_reason(task_id, identity)
        for identity in identities
        if make_ref(identity) not in issued
    }
    return {
        "window": window_payload(window),
        "nodes": [_node_payload(node, issued, refusals) for node in tree.nodes],
        "node_count": tree.node_count,
        "truncated": tree.truncated,
        "refs_issued": len(issued),
        "refs_refused": len(identities) - len(issued),
        "snapshot": _snapshot(tree),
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
    expect = arguments.get("expect")

    # The integrity boundary, before anything else. An elevated target is refused
    # here, with a statement the runtime can report and the owner can act on,
    # rather than being discovered when the operating system refuses the input.
    # A probe that cannot read a token reports "unknown", which is not evidence of
    # elevation; the OS refusal remains the backstop in that case.
    host_integrity = integrity.own_level()
    target_integrity = integrity.level_for_pid(window.process_id)
    if integrity.target_is_above_us(target_integrity, host_integrity):
        raise AccessDeniedByIntegrity(
            "the target window belongs to a process with higher integrity than this "
            "host; the design does not elevate and will not act across that boundary",
            window=window.title, target_integrity=target_integrity,
            host_integrity=host_integrity,
        )

    # The gate comes first: a refused action must not even take a screenshot.
    surface.gate(context.task_id)

    # The pre-action screenshot is what makes a killed action resolvable: if the
    # worker dies mid-step, this image is the last known state of the desktop.
    pre = surface.backend.screenshot(window.handle)
    if not pre:
        raise HostUnavailable("the pre-action screenshot failed; the action was not sent")
    pre_artifact = context.write_artifact(
        f"host-pre-action-{window.handle}-{hashlib.sha256(pre).hexdigest()[:12]}.png",
        bytes(pre), media_type="image/png",
    )
    baseline = observe(surface, window.handle, expect) if expect else None

    requests = [_request_for(surface, context, index, window, step)
                for index, step in enumerate(steps)]
    fingerprint = surface.foreground or (lambda: None)
    sent = surface.guard.dispatch_batch(  # type: ignore[union-attr]
        context.operation_id or context.task_id, requests,
        holder=context.task_id, fingerprint=fingerprint,
    )

    answers = _collect_answers(surface, sent)
    post = observe(surface, window.handle, expect)
    effect, reason = _effect_of(baseline, post, expect)
    return {
        "window": window_payload(window),
        "integrity": {"host": host_integrity, "target": target_integrity},
        "steps": [
            {"index": index, "action": step["action"], "ref": step.get("ref")}
            for index, step in enumerate(steps[:sent])
        ],
        "sent": sent,
        "of": len(steps),
        "effect": effect,
        "effect_reason": reason,
        "baseline": baseline.as_dict() if baseline else None,
        "post": post.as_dict(),
        "answers": answers,
        "pre_action_screenshot": pre_artifact.to_dict(),
    }


def _collect_answers(surface: HostSurface, sent: int) -> list[dict]:
    """Read what the worker said about each step, when the worker can be asked.

    A dispatch that nobody reads is a fire-and-forget: a refusal inside the child
    (a stale reference, an unresponsive window, an action it does not implement)
    would leave the parent reporting "sent" and the caller learning nothing. The
    worker's own answer is therefore read back and a refusal is raised, so the
    failure names the reason instead of surfacing later as a mystery.
    """
    worker = getattr(getattr(surface, "guard", None), "worker", None)
    receive = getattr(worker, "receive", None)
    if receive is None or sent == 0:
        return []
    answers: list[dict] = []
    for _ in range(sent):
        answer = receive()
        answers.append(answer)
        if answer.get("ok") is False:
            raise HostUnavailable(
                f"the worker refused the action: {answer.get('error')}: {answer.get('message')}",
                answer=answer, answers=answers,
            )
    return answers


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
    # The launch is the only moment the identity is certain: the record is taken
    # here, before the window is even reported, so a short-lived process cannot
    # exit and hand its pid to something else before the record exists.
    try:
        take_job = getattr(surface.backend, "take_launch_job", None)
        job = take_job(window.process_id) if callable(take_job) else None
        record = surface.processes.record_launch(
            pid=window.process_id, task_id=context.task_id, executable=executable,
            window_handle=window.handle, job=job,
        )
    except ProcessGone:
        # A launcher that exits immediately leaves nothing to manage. The launch
        # still happened, so it is reported, and the absence of a reference says
        # why rather than pretending the process can be inspected later.
        return {
            "executable": executable,
            "window": window_payload(window),
            "process": None,
            "process_ref": None,
            "process_record": "the process exited before its identity could be recorded",
        }
    return {
        "executable": executable,
        "window": window_payload(window),
        "process": record.as_dict(),
        "process_ref": record.ref,
        "process_record": "recorded at spawn",
    }


def _handler_process(surface: HostSurface, context: ExecutionContext, arguments: dict) -> dict:
    """Inspect or terminate one process this host launched.

    ``inspect`` reads. ``terminate`` snapshots the whole eligible tree, validates
    every node, and then terminates deepest-first with the launched process last;
    see ``sovereign_twin.processes`` for the validation and the receipt.
    """
    action = arguments["action"]
    ref = arguments["process_ref"]
    if action == "inspect":
        return surface.processes.inspect(ref, context.task_id)
    if action == "terminate":
        return surface.processes.terminate(ref, context.task_id)
    raise PolicyDenied(f"unknown process action {action!r}", detail={"action": action})


# -- observation, expectation and the five verifiers (T7) -----------------
#
# A verifier never asks the provider whether it succeeded. It asks the desktop:
# it re-reads, and it compares that read with the state recorded before the
# action. A condition that was already true before the action proves nothing.

def _snapshot(tree: TreeRead) -> str:
    material = "|".join(ref_material(node.identity) for node in _walk(tree.nodes))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _find(tree: TreeRead, key: str) -> ElementIdentity | None:
    """The element a name in an expectation refers to.

    A label and the control beside it often share a name: a Win32 combo box is
    named after its label, so "Choice" is both a static and the combo. An
    expectation may therefore say ``"ComboBox:Choice"`` — control type, then name —
    and this is where that is resolved. Without it a verifier read the label and
    reported a working selection as a failure, on the CI runner, twice.
    """
    wanted_type = None
    name = key
    if ":" in key:
        wanted_type, name = key.split(":", 1)
    for node in _walk(tree.nodes):
        if wanted_type and node.identity.control_type != wanted_type:
            continue
        if node.identity.name == name or node.identity.automation_id == name:
            return node.identity
    return None


def _read_value(surface: HostSurface, window: WindowInfo, identity: ElementIdentity) -> str | None:
    try:
        answer = surface.backend.invoke(window.handle, identity, "read_text")
    except Exception:
        return None
    return str(answer.get("value", "")) if isinstance(answer, dict) else None


@dataclass(frozen=True)
class Observation:
    """What the desktop shows right now, in the terms an ``expect`` speaks."""

    handle: int
    present: bool
    title: str | None
    snapshot: str | None
    values: dict[str, str | None]
    names: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"handle": self.handle, "present": self.present, "title": self.title,
                "snapshot": self.snapshot, "values": self.values, "names": list(self.names)}

    def satisfies(self, expect: dict | None) -> bool:
        if expect and expect.get("window_absent"):
            # "The window is gone" is a real post-condition, and the only one that
            # can be true when nothing is left to read.
            return not self.present
        if not self.present:
            return False
        if not expect:
            return True
        title = expect.get("window_title_contains")
        if title is not None and title not in (self.title or ""):
            return False
        absent = expect.get("element_absent")
        if absent is not None and absent in self.names:
            return False
        wanted = expect.get("element_value_equals") or {}
        for name, value in wanted.items():
            if self.values.get(name) != str(value):
                return False
        return True


def observe(surface: HostSurface, handle: int, expect: dict | None = None) -> Observation:
    """One fresh read, in the terms the ``expect`` block speaks."""
    windows = surface.backend.list_windows()
    window = next((w for w in windows if w.handle == handle), None)
    if window is None:
        return Observation(handle=handle, present=False, title=None, snapshot=None, values={},
                           names=())
    try:
        tree = surface.backend.read_tree(handle)
    except (HostUnavailable, StaleRef):
        # The window was there a moment ago and is not any more: an action closed
        # it. That is an outcome, not a provider failure - the ninth native run
        # saw "Invalid handle ... passed to connect()" for exactly this reason.
        return Observation(handle=handle, present=False, title=None, snapshot=None,
                           values={}, names=())
    names = {node.identity.name or node.identity.automation_id for node in _walk(tree.nodes)}
    values: dict[str, str | None] = {name: None for name in names if name}
    wanted = set(((expect or {}).get("element_value_equals") or {}))
    absent = (expect or {}).get("element_absent")
    if absent:
        wanted.add(absent)
    for name in wanted:
        identity = _find(tree, name)
        values[name] = None if identity is None else _read_value(surface, window, identity)
    return Observation(handle=handle, present=True, title=window.title,
                       snapshot=_snapshot(tree), values=values,
                       names=tuple(sorted(name for name in names if name)))


def _effect_of(baseline: Observation | None, post: Observation, expect: dict | None) -> tuple[str, str]:
    """(effect, reason). An unchanged expectation is not evidence of an effect."""
    if expect is None:
        return ("sent", "no post-condition was declared")
    if not post.satisfies(expect):
        return ("unknown", "the desktop does not show the expected state after the action")
    if baseline is not None and baseline.satisfies(expect):
        return ("unknown", "the expected state was already true before the action")
    return ("confirmed", "the expected state appeared after the action")


# -- the verifiers --------------------------------------------------------

def _verify_list_windows(surface: HostSurface, context: ExecutionContext, arguments: dict,
                         result: dict) -> dict:
    handles = [window["handle"] for window in result.get("windows", [])]
    now = {window.handle for window in surface.backend.list_windows()}
    missing = [handle for handle in handles if handle not in now]
    return {"ok": not missing, "checked": len(handles), "missing": missing,
            "detail": "every window that was listed is still there" if not missing
            else "a window disappeared between the read and the record"}


def _verify_read_tree(surface: HostSurface, context: ExecutionContext, arguments: dict,
                      result: dict) -> dict:
    handle = result["window"]["handle"]
    tree = surface.backend.read_tree(handle)
    snapshot = _snapshot(tree)
    same_window = tree.window.handle == handle
    same_count = tree.node_count == result.get("node_count")
    same_snapshot = snapshot == result.get("snapshot")
    return {"ok": bool(same_window and same_count and same_snapshot),
            "window_unchanged": same_window, "count_unchanged": same_count,
            "snapshot_unchanged": same_snapshot,
            "detail": "the tree is the same tree" if same_window and same_count and same_snapshot
            else "the tree changed during the read"}


def _verify_screenshot(surface: HostSurface, context: ExecutionContext, arguments: dict,
                       result: dict) -> dict:
    artifact = result.get("artifact") or {}
    artifact_id = artifact.get("artifact_id")
    if not artifact_id:
        return {"ok": False, "detail": "no artifact was recorded"}
    checked = context.artifact_store.verify(artifact_id)
    return {"ok": bool(checked.get("ok")), "artifact": artifact_id, "detail": checked}


def _verify_act(surface: HostSurface, context: ExecutionContext, arguments: dict,
                result: dict) -> dict:
    handle = result["window"]["handle"]
    steps = arguments.get("steps") or []
    state_steps = [step for step in steps if step.get("action") in WINDOW_STATE_ACTIONS]
    if state_steps:
        # The worker's answer is not the evidence. The state is read again, from
        # the window, after the batch has finished.
        expected = WINDOW_STATE_ACTIONS[state_steps[-1]["action"]]
        state = surface.backend.window_state(handle)
        return {"ok": bool(state.get(expected)), "expected": expected, "state": state,
                "detail": (f"the window is {expected}" if state.get(expected)
                           else f"the window did not reach {expected}")}
    expect = arguments.get("expect")
    baseline_payload = result.get("baseline")
    baseline = (Observation(**{key: baseline_payload[key] for key in
                               ("handle", "present", "title", "snapshot", "values", "names")})
                if baseline_payload else None)
    post = observe(surface, handle, expect)
    effect, reason = _effect_of(baseline, post, expect)
    return {"ok": effect == "confirmed" if expect else post.present,
            "effect": effect, "reason": reason,
            "expect": expect, "post": post.as_dict(),
            "detail": "the desktop shows the expected state" if effect == "confirmed"
            else reason}


def _verify_process(surface: HostSurface, context: ExecutionContext, arguments: dict,
                    result: dict) -> dict:
    if arguments["action"] == "terminate":
        outcomes = result.get("outcomes") or []
        unsettled = [outcome for outcome in outcomes
                     if outcome.get("status") not in ("exited_naturally", "terminated_graceful",
                                                      "terminated_killed")]
        return {"ok": result.get("result") == "ok" and not unsettled,
                "result": result.get("result"), "unsettled": unsettled,
                "detail": ("every recorded process is gone" if result.get("result") == "ok"
                           else "at least one process was not settled")}
    state = result.get("state")
    if state == "running":
        again = surface.processes.inspect(arguments["process_ref"], context.task_id)
        return {"ok": again.get("state") == "running", "state": again.get("state"),
                "detail": "the process is still the recorded process"}
    return {"ok": state == "exited_naturally", "state": state,
            "detail": "the process is not running"}


def _verify_launch(surface: HostSurface, context: ExecutionContext, arguments: dict,
                   result: dict) -> dict:
    window = result.get("window") or {}
    pid = window.get("pid")
    windows = surface.backend.list_windows()
    found = [w for w in windows if w.process_id == pid]
    return {"ok": bool(found), "pid": pid,
            "handle": found[0].handle if found else None,
            "detail": "the launched process produced a window" if found
            else "the process started without a window, or did not start"}


# -- registration ---------------------------------------------------------

def _specs(surface: HostSurface) -> list[ToolSpec]:
    def bind(handler):
        def call(context: ExecutionContext, arguments: dict) -> dict:
            return handler(surface, context, arguments)
        return call

    def bind_verifier(verifier):
        def check(context: ExecutionContext, arguments: dict, result: dict) -> dict:
            return verifier(surface, context, arguments, result)
        return check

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
            verifier=bind_verifier(_verify_list_windows),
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
            verifier=bind_verifier(_verify_read_tree),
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
            verifier=bind_verifier(_verify_screenshot),
            tags=["host", "windows", "read", "screen"],
        ),
        ToolSpec(
            name=ACT,
            description=(
                "Perform up to eight UI actions in one window: invoke, click, type, "
                "keypress, set_value, select, focus, close_window. Needs a live owner "
                "grant and the desktop lease. An owner approval is required for "
                "close_window (it can discard unsaved work), for typing text that looks "
                "like a path or a command, and for these accelerators: ALT+F4, CTRL+W, "
                "CTRL+Q, CTRL+SHIFT+ESC, WIN+R, CTRL+ALT+DELETE, SHIFT+DELETE. A tainted "
                "task needs an approval for any write."
            ),
            input_schema=ACT_SCHEMA,
            risk=Risk.MEDIUM, side_effect=SideEffect.WRITE, source="host",
            handler=bind(_handler_act),
            verifier=bind_verifier(_verify_act),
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
            verifier=bind_verifier(_verify_launch),
            tags=["host", "windows", "write", "launch"],
        ),
        ToolSpec(
            name=PROCESS,
            description=(
                "Inspect or terminate a process this host launched. The only handle is a "
                "process reference from host.windows_launch: the schema accepts no pid, "
                "no name and no path, so nothing can be terminated by guesswork. inspect "
                "reports the recorded identity, the current state and whether the pid has "
                "been reused. terminate revalidates every process in the launched tree, "
                "terminates descendants deepest-first and the launched process last, and "
                "returns a receipt naming what was observed for each one. It needs an "
                "owner approval, and a process whose identity or ancestry cannot be "
                "established is never signalled."
            ),
            input_schema=PROCESS_SCHEMA,
            risk=Risk.HIGH, side_effect=SideEffect.WRITE, source="host",
            handler=bind(_handler_process),
            verifier=bind_verifier(_verify_process),
            tags=["host", "windows", "process", "write"],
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
