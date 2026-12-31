"""The desktop provider seam (T3).

One protocol, two implementations, and no Windows import at module import time:

* ``WindowsBackend`` - the six-method contract every provider satisfies.
* ``NullBackend`` - refuses everything. It is what runs off Windows, and what
  runs when the host is disabled, so a missing provider is a refusal rather than
  a crash.
* ``PywinautoBackend`` - the real provider, over pywinauto's ``uia`` and
  ``win32`` backends, imported lazily inside the methods.

The seam exists so that nothing above it can reach a Windows API directly: every
read, every action and every screenshot goes through these six methods, which is
what lets the guard, the tools and the tests share one boundary.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, Sequence, runtime_checkable

from . import launch_job
from .errors import (
    AccessDeniedByIntegrity,
    ApplicationUnresponsive,
    HostTimeout,
    HostUnavailable,
    StaleRef,
)

#: Caps applied to every tree read. They are limits on what one read may return,
#: not tuning knobs: a tree larger than this is truncated and the caller is told.
MAX_DEPTH = 8
MAX_NODES = 400

#: The actions the seam will carry. Anything else is refused before a provider
#: sees it. The five tools (T6) are built from these, not beside them.
#: Controls whose ``select`` takes the item to select. Everything else toggles.
ITEM_SELECTING_CONTROLS = frozenset({"ComboBox", "ListBox", "ListItem", "TabItem",
                                     "TreeItem", "DataItem", "MenuItem"})

#: Controls that expose the Toggle pattern rather than SelectionItem. Asking a
#: check box for SelectionItem raises NoPatternInterfaceError: the first native run
#: of this action did exactly that.
TOGGLE_CONTROLS = frozenset({"CheckBox", "RadioButton"})

ACTIONS = ("invoke", "click", "type_text", "key", "set_value", "select", "focus",
           "close_window", "read_text", "minimize", "maximize", "restore")

#: Window-state actions, and the state each one must leave behind.
WINDOW_STATE_ACTIONS = {"minimize": "minimized", "maximize": "maximized", "restore": "restored"}

#: How long a responsiveness probe waits for a window to answer.
RESPONSIVE_PROBE_MS = 2000

#: After a missed budget, how long the window is given to answer at all before the
#: refusal stands. Windows forms its own hang verdict on a timer of its own, so a
#: window whose thread has stopped pumping is not called hung the instant our two
#: seconds are up; this is the time that verdict is given to arrive. A window that
#: answers inside it was busy, not hung.
RESPONSIVE_FOLLOW_UP_MS = 5000


def window_is_hung(window_handle: int) -> tuple[bool | None, str]:
    """Ask Windows whether it considers this window hung.

    ``IsHungAppWindow`` is the judgement Task Manager shows. It is a different
    question from "did the window answer within a budget of ours": a window can be
    busy with real work, answer late, and be perfectly alive. Returns
    ``(True, detail)`` when Windows says the window is not responding,
    ``(False, detail)`` when it says it is, and ``(None, detail)`` when this
    platform cannot answer at all.
    """
    if not sys.platform.startswith("win"):
        return None, "no Windows hung-window API on this platform"
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsHungAppWindow.restype = wintypes.BOOL
        user32.IsHungAppWindow.argtypes = [wintypes.HWND]
        hung = bool(user32.IsHungAppWindow(wintypes.HWND(int(window_handle))))
    except Exception as exc:  # noqa: BLE001 - a failed query is not a verdict
        return None, f"the hung-window query failed: {exc}"
    return hung, ("Windows reports the window as not responding" if hung
                  else "Windows reports the window as responding")


@dataclass(frozen=True)
class Rect:
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    def as_tuple(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.right, self.bottom)


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    title: str
    class_name: str
    process_id: int
    rect: Rect
    visible: bool
    backend: str


@dataclass(frozen=True)
class ElementIdentity:
    """Everything that identifies one element, and nothing that can be cached.

    ``runtime_id`` is None for the win32 backend, which has no such concept; the
    other fields carry the identity there.
    """

    window_handle: int
    control_type: str
    automation_id: str
    name: str
    class_name: str
    rect: Rect
    runtime_id: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ElementNode:
    identity: ElementIdentity
    depth: int
    enabled: bool
    children: tuple["ElementNode", ...] = ()


@dataclass(frozen=True)
class TreeRead:
    window: WindowInfo
    nodes: tuple[ElementNode, ...]
    node_count: int
    truncated: bool
    max_depth: int
    max_nodes: int


@runtime_checkable
class WindowsBackend(Protocol):
    """The six methods every provider satisfies."""

    def list_windows(self) -> tuple[WindowInfo, ...]: ...

    def read_tree(self, window_handle: int) -> TreeRead: ...

    def resolve(self, window_handle: int, identity: ElementIdentity) -> ElementIdentity: ...

    def invoke(self, window_handle: int, identity: ElementIdentity, action: str, **kwargs: Any) -> dict[str, Any]: ...

    def screenshot(self, window_handle: int) -> bytes: ...

    def launch(self, executable: str, args: Sequence[str] = ()) -> WindowInfo: ...

    def window_state(self, window_handle: int) -> dict[str, Any]: ...


class NullBackend:
    """Refuses every operation. The off-Windows and disabled-host provider."""

    def __init__(self, reason: str = "no Windows desktop provider is available") -> None:
        self.reason = reason

    def _refuse(self) -> None:
        raise HostUnavailable(self.reason)

    def list_windows(self) -> tuple[WindowInfo, ...]:
        self._refuse()

    def read_tree(self, window_handle: int) -> TreeRead:
        self._refuse()

    def resolve(self, window_handle: int, identity: ElementIdentity) -> ElementIdentity:
        self._refuse()

    def invoke(self, window_handle: int, identity: ElementIdentity, action: str, **kwargs: Any) -> dict[str, Any]:
        self._refuse()

    def screenshot(self, window_handle: int) -> bytes:
        self._refuse()

    def launch(self, executable: str, args: Sequence[str] = ()) -> WindowInfo:
        self._refuse()

    def window_state(self, window_handle: int) -> dict[str, Any]:
        self._refuse()


def _alive(pid: int) -> bool:
    try:
        import psutil

        return psutil.Process(int(pid)).is_running()
    except Exception:
        return False


def is_foreground(window_handle: int) -> bool:
    """Whether this window is the one the keyboard reaches.

    True when the question cannot be answered on this platform: a check that
    cannot run must never turn a working action into a refusal.
    """
    if not sys.platform.startswith("win"):
        return True
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        GA_ROOT = 2
        handle = int(window_handle)
        # The question is only answerable about a real window in a session that
        # has a foreground window. A CI runner has neither, and a refusal there
        # would be the check failing rather than the action.
        if not user32.IsWindow(wintypes.HWND(handle)):
            return True
        foreground = user32.GetForegroundWindow()
        if not foreground:
            return True
        root = user32.GetAncestor(wintypes.HWND(handle), GA_ROOT) or handle
        return int(foreground) == int(root)
    except Exception:  # pragma: no cover - defensive
        return True


def _control_text(target: Any) -> str | None:
    """What a control holds now, or None when it cannot be read.

    A control that cannot be read is not a failed action: the read-back exists to
    catch a lost keystroke, not to make every control readable.
    """
    # get_value first: on a UIA edit, window_text() is the control's Name, which
    # is the label beside it, so reading that first made a text that landed look
    # like a text that never arrived.
    for reader in ("get_value", "window_text"):
        try:
            value = getattr(target, reader)()
        except Exception:
            continue
        if value is not None:
            return str(value)
    return None


def _require_the_text_landed(before: str | None, after: str | None, text: str) -> None:
    """Raise unless the typed text is now at the end of the control.

    ``type_keys`` sets the focus and then sends keys to whatever has it. When a
    window refuses the focus, or loses it in between, nothing arrives and the
    call still returns - so the control is read back and a typed text that is not
    there is a refusal, not a success.
    """
    if before is None or after is None or not text:
        return
    if after != before and after.endswith(text):
        return
    raise HostUnavailable(
        "the typed text did not land in the control",
        action="type_text", expected_tail=text[-40:], before=before[-80:], after=after[-80:],
    )


def _descendants_of(pid: int, since: float) -> set[int]:
    """Live processes that descend from this pid and started at or after `since`.

    A launched app is not always the process that owns its window: on the owner's
    machine ``python -m sovereign_twin.host.test_app`` started pid 1184 and the
    window belonged to pid 13400, a process 1184 had spawned. Matching only the
    launched pid timed out on a window that was already on screen.

    Two bounds keep a recycled pid from passing as a descendant. The candidate
    must descend from the launched pid by the live parent chain, and it must have
    been created at or after the launch, so a process that already existed when
    the launch happened can never be taken for one the launch created.
    """
    try:
        import psutil
    except Exception:  # pragma: no cover - psutil is a dependency
        return set()
    found: set[int] = set()
    try:
        root = psutil.Process(pid)
    except Exception:
        return found
    try:
        for child in root.children(recursive=True):
            try:
                if child.create_time() >= since:
                    found.add(int(child.pid))
            except Exception:
                continue
    except Exception:
        return found
    return found


def send_message_timeout(window_handle: int, timeout_ms: int) -> tuple[bool | None, str]:
    """Ask a window whether it is answering. Returns (answered, detail).

    ``answered`` is True when Windows reported success, False when the window did
    not answer in time, and None when this platform has no such API. The detail
    string carries the API's own error code, because "the window is hung" and "the
    call was refused" are different facts and the second one is not the window's
    fault.
    """
    if not sys.platform.startswith("win"):
        return None, "no Windows message API on this platform"
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
        user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ssize_t),
        ]
        SMTO_ABORTIFHUNG = 0x0002
        WM_NULL = 0x0000
        result = ctypes.c_ssize_t(0)
        answered = user32.SendMessageTimeoutW(
            wintypes.HWND(window_handle), WM_NULL, 0, 0, SMTO_ABORTIFHUNG,
            int(timeout_ms), ctypes.byref(result),
        )
        if answered:
            return True, f"answered within {timeout_ms} ms"
        return False, f"no answer within {timeout_ms} ms (win32 error {ctypes.get_last_error()})"
    except Exception as exc:  # pragma: no cover - defensive
        return None, f"the probe could not run: {exc!r}"


def _key_sequence(keys: Any) -> str:
    """The provider's key sequence from what the tool schema sends.

    The schema takes a list of key strings so a planner can say ``["^a"]`` or
    ``["{ENTER}"]``; pywinauto takes one sequence such as ``"^a"``. Joining is the
    whole translation, and an empty result is a refusal rather than a no-op.
    """
    if keys is None:
        return ""
    if isinstance(keys, str):
        return keys
    if isinstance(keys, (list, tuple)):
        return "".join(str(part) for part in keys)
    return str(keys)


#: The sequences that mean "select everything", in the provider's syntax.
SELECT_ALL_SEQUENCES = frozenset({"^a", "^{a}"})


def _is_select_all(sequence: str) -> bool:
    return sequence.strip().lower() in SELECT_ALL_SEQUENCES


def _selection_text(target: Any) -> str | None:
    """The control's selected text, or None when it exposes no selection."""
    reader = getattr(target, "selected_text", None)
    if not callable(reader):
        return None
    try:
        return str(reader() or "")
    except Exception:
        return None


def _select_all_with_the_control(target: Any) -> str:
    """Select everything the way the control itself supports. Returns the method.

    A keystroke only reaches a control that holds the keyboard focus, and the
    owner's machine showed what that costs: Ctrl+A arrived, selected nothing, and
    the replacement text was appended to the old value while the action reported
    success. Where the shortcut cannot be trusted, the selection is made through
    the control's own interface, which does not depend on focus at all.
    """
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SendMessageW.restype = ctypes.c_ssize_t
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                        wintypes.WPARAM, wintypes.LPARAM]
        handle = int(getattr(target, "handle", 0) or 0)
        if handle:
            EM_SETSEL = 0x00B1
            user32.SendMessageW(wintypes.HWND(handle), EM_SETSEL, 0, -1)
            return "EM_SETSEL"
    except Exception:
        pass
    try:
        target.text_range().select()
        return "the UIA text range"
    except Exception:
        return ""


def _ensure_selection(target: Any, sequence: str, selection: str | None) -> str | None:
    """Make a select-all sequence actually select, and say what proved it.

    The keystroke is tried first and its effect is read back. When nothing is
    selected the control's own interface is used, and a control that offers
    neither is refused rather than reported as a success.
    """
    if not _is_select_all(sequence):
        return selection
    if selection:
        return selection
    method = _select_all_with_the_control(target)
    if not method:
        raise HostUnavailable(
            "the select-all shortcut selected nothing and the control offers no "
            "way to select: the key did not reach it",
            action="key", keys=sequence,
        )
    return _selection_text(target) or f"selected through {method}"


def _require_actionable(target: Any) -> str:
    """Refuse a control that cannot receive this action, before sending it.

    A disabled or invisible control swallows an invoke or a click and returns
    without a word, which is a false receipt. Both are readable before the fact,
    so they are refused rather than reported as performed. What a click or an
    invoke actually did is not readable in general: the receipt says the
    preconditions held, and never more than that.
    """
    for reader, label in (("is_enabled", "enabled"), ("is_visible", "visible")):
        check = getattr(target, reader, None)
        if not callable(check):
            continue
        try:
            state = check()
        except Exception:
            continue
        if state is False:
            raise HostUnavailable(
                f"the control is not {label}, so the action would do nothing",
                action="act", control=label,
            )
    return "enabled and visible where the control reports them"


def _toggle(target: Any) -> None:
    """Toggle a check box or radio button through the pattern it exposes."""
    toggle = getattr(target, "toggle", None)
    if callable(toggle):
        toggle()
        return
    target.select()


def _toggle_state(target: Any) -> Any:
    getter = getattr(target, "get_toggle_state", None)
    if not callable(getter):
        return None
    try:
        return getter()
    except Exception:
        return None


def _current_text(target: Any) -> str | None:
    """What the control says it currently holds, by whichever accessor works."""
    for name in ("get_value", "selected_text", "window_text"):
        reader = getattr(target, name, None)
        if not callable(reader):
            continue
        try:
            value = reader()
        except Exception:
            continue
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        return str(value)
    return None


def _select_item(target: Any, item: str) -> None:
    """Select one item, and if the direct call does nothing, go through the list.

    A collapsed combo box can accept ``select(item)`` and change nothing. The
    second attempt expands it, selects the item wrapper itself, and collapses it
    again; the caller then reads the control back and refuses if it is unchanged.
    """
    target.select(item)
    if _current_text(target) == item:
        return
    expand = getattr(target, "expand", None)
    items = getattr(target, "items", None)
    collapse = getattr(target, "collapse", None)
    if not callable(expand) or not callable(items):
        return
    try:
        expand()
    except Exception:
        return
    try:
        for candidate in items():
            label = None
            for reader in ("window_text", "name"):
                value = getattr(candidate, reader, None)
                if callable(value):
                    try:
                        label = value()
                    except Exception:
                        label = None
                    if label:
                        break
            if label is None:
                info = getattr(candidate, "element_info", None)
                label = getattr(info, "name", None)
            if str(label) == item:
                candidate.select()
                break
    finally:
        if callable(collapse):
            try:
                collapse()
            except Exception:
                pass


def select_match(candidates: Sequence[ElementIdentity], wanted: ElementIdentity,
                 window_handle: int) -> ElementIdentity:
    """Pick the one element a reference names, or refuse.

    Zero matches and more than one match are both refusals: an action is never
    sent to an element chosen by a guess.
    """
    matches = [c for c in candidates if PywinautoBackend._matches(c, wanted)]
    if not matches:
        raise StaleRef("the element is no longer present", handle=int(window_handle))
    if len(matches) > 1:
        raise StaleRef(
            "the reference is ambiguous: more than one element matches",
            handle=int(window_handle), matches=len(matches),
        )
    return matches[0]


class PywinautoBackend:
    """The real provider, over pywinauto.

    pywinauto and pywin32 are imported inside the methods, never at module
    scope: the Linux suite imports this module and must stay importable.
    """

    def __init__(self, *, backend: str = "uia", max_depth: int = MAX_DEPTH,
                 max_nodes: int = MAX_NODES, contain_launches: bool = True) -> None:
        if backend not in {"uia", "win32"}:
            raise ValueError(f"unknown pywinauto backend {backend!r}")
        self.backend = backend
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        #: Whether a launch is put into its own job object. On by default; the
        #: tests that exercise the window poll with a stand-in process switch it
        #: off, because a contained launch starts a real process by design.
        self.contain_launches = contain_launches
        self._dpi_declared = False
        #: One job object per launch, keyed by pid, handed to the process record.
        self._launch_jobs: dict[int, Any] = {}

    def take_launch_job(self, pid: int) -> Any:
        """The job object for a launched process, once, or None."""
        return self._launch_jobs.pop(int(pid), None)

    # -- availability -----------------------------------------------------

    @staticmethod
    def available() -> bool:
        if not sys.platform.startswith("win"):
            return False
        try:
            import pywinauto  # noqa: F401
        except Exception:
            return False
        return True

    def _require(self) -> None:
        if not self.available():
            raise HostUnavailable(
                "pywinauto is not importable on this platform; the host needs Windows"
            )

    def _declare_dpi_awareness(self) -> None:
        """Declare DPI awareness once, so rectangles are physical pixels.

        Failure is not fatal: the read still works, and the caller records the
        coordinates it got.
        """
        if self._dpi_declared:
            return
        self._dpi_declared = True
        try:
            import ctypes

            # PROCESS_PER_MONITOR_DPI_AWARE = 2, and the newer per-monitor-v2
            # context where the build supports it.
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    # -- helpers ----------------------------------------------------------

    @staticmethod
    def _rect(rectangle: Any) -> Rect:
        try:
            return Rect(int(rectangle.left), int(rectangle.top),
                        int(rectangle.right), int(rectangle.bottom))
        except Exception:
            return Rect()

    def _identity(self, wrapper: Any, window_handle: int) -> ElementIdentity:
        info = getattr(wrapper, "element_info", None)
        runtime_id = None
        if info is not None:
            try:
                raw = info.runtime_id
                runtime_id = tuple(str(part) for part in raw) if raw else None
            except Exception:
                runtime_id = None
        return ElementIdentity(
            window_handle=int(window_handle),
            control_type=str(getattr(info, "control_type", "") or ""),
            automation_id=str(getattr(info, "automation_id", "") or ""),
            name=str(getattr(info, "name", "") or ""),
            class_name=str(getattr(info, "class_name", "") or ""),
            rect=self._rect(getattr(info, "rectangle", None)),
            runtime_id=runtime_id,
        )

    def _window_info(self, wrapper: Any) -> WindowInfo:
        info = getattr(wrapper, "element_info", None)
        return WindowInfo(
            handle=int(getattr(info, "handle", 0) or 0),
            title=str(getattr(info, "name", "") or ""),
            class_name=str(getattr(info, "class_name", "") or ""),
            process_id=int(getattr(info, "process_id", 0) or 0),
            rect=self._rect(getattr(info, "rectangle", None)),
            visible=bool(getattr(wrapper, "is_visible", lambda: False)()),
            backend=self.backend,
        )

    def _normalize(self, exc: BaseException, *, action: str) -> Exception:
        """Map a provider exception onto the host taxonomy."""
        name = type(exc).__name__
        if isinstance(exc, (HostUnavailable, StaleRef, HostTimeout, AccessDeniedByIntegrity)):
            return exc
        if "ElementNotFound" in name or "ElementNotEnabled" in name or "NoSuchElement" in name:
            return StaleRef(f"{action}: the element is gone", action=action, cause=name)
        if "ElementNotVisible" in name or "WindowNotVisible" in name:
            return StaleRef(f"{action}: the element is not visible", action=action, cause=name)
        if "Timeout" in name:
            return HostTimeout(f"{action}: timed out", action=action, cause=name)
        if "AccessDenied" in str(exc) or "E_ACCESSDENIED" in str(exc):
            return AccessDeniedByIntegrity(f"{action}: access denied by the operating system",
                                           action=action, cause=name)
        if "InvalidWindowHandle" in name or "InvalidHandle" in name:
            return StaleRef(f"{action}: the window handle is no longer valid",
                            action=action, cause=name)
        return HostUnavailable(f"{action}: provider failure ({name}: {exc})",
                               action=action, cause=name)

    def _connect(self, window_handle: int) -> Any:
        from pywinauto import Application

        app = Application(backend=self.backend).connect(handle=int(window_handle))
        return app.window(handle=int(window_handle))

    def _probe_responsive(self, window_handle: int) -> dict | None:
        """Refuse to work against a window Windows considers hung.

        Two questions, in this order. First ``SendMessageTimeout``: did the window
        answer within ``RESPONSIVE_PROBE_MS``? That is a budget of ours, and a
        window busy with real work can miss it while being perfectly alive - which
        is what made one native test fail three times on a loaded runner after
        passing on the same code an hour earlier. So a missed budget is not a
        verdict. Windows is asked, through ``IsHungAppWindow``, whether it
        considers the window hung - the judgement Task Manager shows - and the
        window is given ``RESPONSIVE_FOLLOW_UP_MS`` to answer after all, because
        Windows forms that verdict on a timer of its own. Windows says hung ->
        refused, exactly as before. The window answers inside the follow-up -> the
        act is allowed, and the finding is returned so the caller records that the
        window was busy rather than hung. Windows cannot say -> refused, because an
        unanswerable question is not permission. Neither the verdict nor an answer
        arrives -> refused as unresponsive.

        The *message result* of the probe is still never consulted: ``WM_NULL`` is
        defined to return 0, so a healthy window would look exactly like a hung
        one. That mistake made every window look unresponsive on the first native
        run, and a healthy window is a test because of it.
        """
        answered, detail = send_message_timeout(int(window_handle), RESPONSIVE_PROBE_MS)
        if answered is None:
            # No Windows API here at all: the probe is a safety net, and its
            # absence proves nothing about the window.
            return None
        if answered:
            return None
        first_miss = detail
        deadline = time.monotonic() + RESPONSIVE_FOLLOW_UP_MS / 1000.0
        while True:
            hung, hung_detail = window_is_hung(int(window_handle))
            if hung is True:
                raise ApplicationUnresponsive(
                    "the window is hung: Windows reports it as not responding",
                    handle=int(window_handle),
                    detail=f"{first_miss}; {hung_detail}",
                )
            if hung is None:
                raise ApplicationUnresponsive(
                    "the window did not answer the responsiveness probe and this platform "
                    "could not say whether it is hung",
                    handle=int(window_handle), detail=f"{first_miss}; {hung_detail}",
                )
            if time.monotonic() >= deadline:
                break
            # Still not called hung by Windows, so ask the window itself once more.
            # A busy window answers here; a window whose thread has stopped pumping
            # never does, and the refusal below is then the truth.
            answered_again, later = send_message_timeout(int(window_handle), RESPONSIVE_PROBE_MS)
            if answered_again is None:
                return None
            if answered_again:
                return {"busy": True, "handle": int(window_handle),
                        "probe": f"{first_miss}; then {later}",
                        "hung_check": hung_detail,
                        "note": "the window missed the first probe budget but answered "
                                "again; it is busy, not hung"}
        raise ApplicationUnresponsive(
            "the window did not answer the responsiveness probe and Windows does not "
            "report it as hung either; it is unresponsive",
            handle=int(window_handle), detail=f"{first_miss}; {hung_detail}",
        )

    # -- the six methods --------------------------------------------------

    def list_windows(self) -> tuple[WindowInfo, ...]:
        self._require()
        self._declare_dpi_awareness()
        try:
            return self._enumerate_top_level()
        except Exception as exc:
            raise self._normalize(exc, action="list_windows") from exc

    def _enumerate_top_level(self) -> tuple[WindowInfo, ...]:
        """Every visible top-level window, from Win32 rather than from UIA.

        ``EnumWindows`` walks the real top-level window list, which includes an
        owned dialog. A UIA desktop walk does not: in the accessibility tree an
        owned window is nested under its owner, so a dialog that is plainly a
        window on screen is missing from the desktop's child list. The eighth
        native run is what showed the difference.
        """
        import win32gui
        import win32process

        found: list[WindowInfo] = []
        seen: set[int] = set()

        def callback(handle: int, _param: object) -> bool:
            if handle in seen or not win32gui.IsWindowVisible(handle):
                return True
            seen.add(handle)
            try:
                left, top, right, bottom = win32gui.GetWindowRect(handle)
                _, pid = win32process.GetWindowThreadProcessId(handle)
                found.append(WindowInfo(
                    handle=int(handle),
                    title=win32gui.GetWindowText(handle),
                    class_name=win32gui.GetClassName(handle),
                    process_id=int(pid or 0),
                    rect=Rect(int(left), int(top), int(right), int(bottom)),
                    visible=True,
                    backend=self.backend,
                ))
            except Exception:
                pass
            return True

        win32gui.EnumWindows(callback, None)
        return tuple(found)

    def read_tree(self, window_handle: int) -> TreeRead:
        self._require()
        self._declare_dpi_awareness()
        self._probe_responsive(window_handle)
        try:
            wrapper = self._connect(window_handle)
            window = self._window_info(wrapper)
            state = {"count": 0, "truncated": False}

            def walk(node: Any, depth: int) -> ElementNode | None:
                if depth > self.max_depth or state["count"] >= self.max_nodes:
                    state["truncated"] = True
                    return None
                state["count"] += 1
                children: list[ElementNode] = []
                if depth < self.max_depth:
                    try:
                        descendants = node.children()
                    except Exception:
                        descendants = []
                    for child in descendants:
                        built = walk(child, depth + 1)
                        if built is not None:
                            children.append(built)
                return ElementNode(
                    identity=self._identity(node, window_handle),
                    depth=depth,
                    enabled=bool(getattr(node, "is_enabled", lambda: True)()),
                    children=tuple(children),
                )

            nodes: list[ElementNode] = []
            for child in wrapper.children():
                built = walk(child, 1)
                if built is not None:
                    nodes.append(built)
            return TreeRead(
                window=window, nodes=tuple(nodes), node_count=state["count"],
                truncated=state["truncated"], max_depth=self.max_depth,
                max_nodes=self.max_nodes,
            )
        except Exception as exc:
            raise self._normalize(exc, action="read_tree") from exc

    def resolve(self, window_handle: int, identity: ElementIdentity) -> ElementIdentity:
        self._require()
        try:
            wrapper = self._connect(window_handle)
            _, candidates = self._candidates(wrapper, window_handle, identity)
            return select_match(candidates, identity, window_handle)
        except StaleRef:
            raise
        except Exception as exc:
            raise self._normalize(exc, action="resolve") from exc

    def _candidates(self, wrapper: Any, window_handle: int,
                    wanted: ElementIdentity) -> tuple[list[Any], list[ElementIdentity]]:
        """Every descendant, filtered here rather than by the provider.

        The previous version asked pywinauto to filter, with keyword arguments
        (``auto_id``, ``title``) that this version's ``build_condition`` does not
        accept. Chasing the right keyword for each pywinauto release would couple
        the host to versions it cannot pin, so the filter is done in Python
        against the identity fields, which are ours. It is slower and it is
        version-independent; the walk stops as soon as a second match is found,
        because a second match is a refusal anyway.
        """
        wrappers: list[Any] = []
        candidates: list[ElementIdentity] = []
        for child in wrapper.descendants():
            current = self._identity(child, window_handle)
            if not self._matches(current, wanted):
                continue
            wrappers.append(child)
            candidates.append(current)
            if len(candidates) > 1:
                break
        return wrappers, candidates

    @staticmethod
    def _matches(current: ElementIdentity, wanted: ElementIdentity) -> bool:
        """Identity comparison: every field that can change must still agree."""
        if wanted.runtime_id and current.runtime_id and current.runtime_id != wanted.runtime_id:
            return False
        if wanted.control_type and current.control_type != wanted.control_type:
            return False
        if wanted.automation_id and current.automation_id != wanted.automation_id:
            return False
        if wanted.name and current.name != wanted.name:
            return False
        if wanted.class_name and current.class_name != wanted.class_name:
            return False
        if wanted.rect != Rect() and current.rect != wanted.rect:
            return False
        return True

    def invoke(self, window_handle: int, identity: ElementIdentity, action: str, **kwargs: Any) -> dict[str, Any]:
        self._require()
        if action not in ACTIONS:
            raise HostUnavailable(f"unknown action {action!r}", action=action)
        busy = self._probe_responsive(window_handle)
        result = self._invoke_checked(window_handle, identity, action, **kwargs)
        if busy is not None and isinstance(result, dict):
            # Visible in the record, not swallowed: the act ran against a window
            # that missed the probe budget while Windows said it was responding.
            result = {**result, "probe": busy}
        return result

    def _invoke_checked(self, window_handle: int, identity: ElementIdentity, action: str,
                        **kwargs: Any) -> dict[str, Any]:
        try:
            if action in WINDOW_STATE_ACTIONS:
                # A window-state change is a window operation, like close: there
                # is no element to resolve, and the read-back is what decides
                # whether it happened.
                wrapper = self._connect(window_handle)
                if action == "minimize":
                    wrapper.minimize()
                elif action == "maximize":
                    wrapper.maximize()
                else:
                    wrapper.restore()
                state = self.window_state(window_handle)
                expected = WINDOW_STATE_ACTIONS[action]
                if not state.get(expected):
                    raise HostUnavailable(
                        "the window did not reach the requested state",
                        action=action, state=state, expected=expected,
                    )
                return {"action": action, "performed": True, "verified": True, "state": state}
            if action == "close_window":
                # Closing is a window operation. Resolving an element first asked
                # the provider for a control that the close is about to destroy,
                # which failed as a stale reference before the close was sent.
                self._connect(window_handle).close()
                return {"action": action, "performed": True}
            wrapper = self._connect(window_handle)
            wrappers, candidates = self._candidates(wrapper, window_handle, identity)
            chosen = select_match(candidates, identity, window_handle)
            target = wrappers[candidates.index(chosen)]
            if action == "click":
                preconditions = _require_actionable(target)
                target.click_input()
                return {"action": action, "performed": True,
                        "verified": preconditions}
            if action == "type_text":
                text = str(kwargs.get("text", ""))
                # The keys go to whatever holds the foreground, so the window is
                # brought forward first. Without this a window that never had the
                # foreground received nothing while the action reported success.
                try:
                    wrapper.set_focus()
                except Exception:
                    pass
                before = _control_text(target)
                target.type_keys(text, with_spaces=True)
                _require_the_text_landed(before, _control_text(target), text)
                return {"action": action, "performed": True, "value_after": _control_text(target)}
            if action == "key":
                # ``keys`` arrives as a list from the tool schema and as one
                # sequence at the provider. Stringifying the list sent the literal
                # text "['^a']" to the application, which is a false receipt: the
                # action reported success and typed nonsense. The tenth-round
                # defect class, caught before it reached a native run.
                sequence = _key_sequence(kwargs.get("keys"))
                if not sequence:
                    raise HostUnavailable("keypress needs at least one key", action=action)
                try:
                    wrapper.set_focus()
                except Exception:
                    pass
                target.type_keys(sequence, with_spaces=True)
                # A keystroke goes to whatever holds the foreground. If this
                # window lost it between the focus and the send, the application
                # never saw the key and reporting success would be a false
                # receipt, which is the class this project has already paid for
                # once with select.
                if not self._is_foreground(window_handle):
                    raise HostUnavailable(
                        "the window did not hold the foreground while the keys were sent",
                        action=action, keys=sequence,
                    )
                # Sending a key is not the same as the application acting on it:
                # on the owner's machine Ctrl+A selected nothing and the
                # replacement was appended to the old value.
                selection = _ensure_selection(target, sequence, _selection_text(target))
                return {"action": action, "performed": True, "keys": sequence,
                        "selection": selection}
            if action == "invoke":
                preconditions = _require_actionable(target)
                target.invoke()
                return {"action": action, "performed": True,
                        "verified": preconditions}
            if action == "set_value":
                value = str(kwargs.get("text", ""))
                try:
                    target.set_edit_text(value)
                except Exception:
                    target.type_keys(value, with_spaces=True)
                return {"action": action, "performed": True, "value": value}
            if action == "select":
                # The pattern is chosen by control type, and the result is read
                # back. A select that returns without changing the control is a
                # false receipt, which is exactly what the first native run of this
                # action produced: dispatched, no error, nothing selected.
                item = kwargs.get("text")
                item = str(item) if item not in (None, "") else None
                if identity.control_type in TOGGLE_CONTROLS:
                    _toggle(target)
                    return {"action": action, "performed": True, "item": None,
                            "verified": _toggle_state(target)}
                before = _current_text(target)
                if item is None:
                    target.select()
                else:
                    _select_item(target, item)
                after = _current_text(target)
                if item is not None and after != item:
                    raise HostUnavailable(
                        "select returned without changing the control",
                        control=identity.name, wanted=item, actual=after, before=before,
                    )
                return {"action": action, "performed": True, "item": item,
                        "verified": after}
            if action == "focus":
                target.set_focus()
                # Whether the control took the focus is readable, so it is read.
                # A control that reports nothing leaves the receipt saying so
                # rather than claiming a focus it cannot show.
                probe = getattr(target, "has_keyboard_focus", None)
                if callable(probe):
                    try:
                        focused = probe()
                    except Exception:
                        focused = None
                    if focused is False:
                        raise HostUnavailable(
                            "the control did not take the keyboard focus", action=action
                        )
                    return {"action": action, "performed": True, "focus_verified": bool(focused)}
                return {"action": action, "performed": True, "focus_verified": None}
            if action == "read_text":
                # The same order the select verification uses: a combo box has no
                # get_value() on a dropdown list and its window_text() is the label
                # beside it, so selected_text() is what actually holds the selection.
                # Reading only get_value/window_text made a working selection look
                # like a failed one on the CI runner.
                return {"action": action, "value": str(_current_text(target) or "")}
            raise HostUnavailable(f"unknown action {action!r}", action=action)
        except (StaleRef, HostUnavailable):
            raise
        except Exception as exc:
            raise self._normalize(exc, action=action) from exc

    def window_state(self, window_handle: int) -> dict[str, Any]:
        """Read the window's state from Windows, not from the call that set it."""
        self._require()
        try:
            wrapper = self._connect(window_handle)
            minimized = bool(wrapper.is_minimized())
            maximized = bool(wrapper.is_maximized())
        except Exception as exc:  # noqa: BLE001
            raise self._normalize(exc, action="window_state") from exc
        return {
            "minimized": minimized,
            "maximized": maximized,
            "restored": not minimized and not maximized,
        }

    def screenshot(self, window_handle: int) -> bytes:
        self._require()
        try:
            wrapper = self._connect(window_handle)
            image = wrapper.capture_as_image()
            import io

            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            return buffer.getvalue()
        except Exception as exc:
            raise self._normalize(exc, action="screenshot") from exc

    def _is_foreground(self, window_handle: int) -> bool:
        return is_foreground(window_handle)

    def launch(self, executable: str, args: Sequence[str] = (),
               timeout_s: float = 20.0) -> WindowInfo:
        """Start a process and return the window it opens.

        Not pywinauto's ``Application.start``: that waits for input idle on the
        child, and a child that is not a GUI process yet — ``python.exe`` running a
        module that creates its window afterwards — is refused with
        ``WaitForInputIdle: the specified process is not a GUI process`` (error
        1471). The tool's contract is "the window appeared", not "the process
        reached idle", so this starts the process and waits for a window owned by
        its pid, which is the thing the caller actually needs.
        """
        self._require()
        import subprocess
        import time

        command = [str(executable), *[str(arg) for arg in args]]
        job = None
        process = None
        if self.contain_launches and launch_job.available():
            # Contained launch: the job exists before the process runs, and the
            # process is suspended until it is a member of it.
            job = launch_job.LaunchJob()
            try:
                pid = job.start(command)
            except launch_job.LaunchContainmentError:
                raise
            except OSError as exc:
                raise self._normalize(exc, action="launch") from exc
        else:
            try:
                process = subprocess.Popen(command, close_fds=True)
            except OSError as exc:
                raise self._normalize(exc, action="launch") from exc
            pid = process.pid

        deadline = time.monotonic() + max(0.1, float(timeout_s))
        started_at = time.time()
        try:
            import psutil

            started_at = psutil.Process(pid).create_time()
        except Exception:
            pass
        # The window may belong to the launched process or to a process it
        # spawned, so the set of pids that count as "the launch" grows while the
        # loop runs and is never narrowed: a parent that exits after starting its
        # window's owner must not take the match away with it.
        known = {int(pid)}
        exited_at: float | None = None
        while time.monotonic() < deadline:
            known |= _descendants_of(pid, started_at)
            if job is not None:
                # The job knows its members after the launched process is gone,
                # which the parent-chain walk cannot: a launcher that starts the
                # app and exits leaves the window's owner in the job.
                try:
                    known |= {int(member) for member in job.pids()}
                except Exception:
                    pass
            for window in self.list_windows():
                if window.process_id in known:
                    if job is not None:
                        # Reachable by both pids: the caller looks the job up by
                        # the window's pid, which is not the launched pid when a
                        # launcher spawned the app.
                        self._launch_jobs[int(pid)] = job
                        self._launch_jobs[int(window.process_id)] = job
                    return window
            exit_code = job.poll() if job is not None else process.poll()
            if exit_code is not None:
                # A launcher is allowed to start the app and exit: the window's
                # owner may still be alive in the same launch. Only when nothing
                # the launch started is still running, and a moment has passed in
                # which a just-spawned child could appear, is the exit the answer.
                if exited_at is None:
                    exited_at = time.monotonic()
                still_running = any(_alive(member) for member in known if member != int(pid))
                if not still_running and time.monotonic() - exited_at > 0.25:
                    if job is not None:
                        job.close()
                    raise HostUnavailable(
                        "the process exited before opening a window",
                        executable=str(executable), exit_code=exit_code,
                    )
            time.sleep(0.2)
        if job is not None:
            self._launch_jobs[int(pid)] = job
        raise HostTimeout(
            f"the process started but no window owned by pid {pid} appeared "
            f"within {timeout_s:.0f} s",
            executable=str(executable), pid=pid,
        )


def default_backend(**kwargs: Any) -> WindowsBackend:
    """The provider to use: pywinauto where it can run, a refusal everywhere else."""
    if PywinautoBackend.available():
        return PywinautoBackend(**kwargs)
    return NullBackend("no Windows desktop provider is available on this platform")
