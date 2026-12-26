"""Presence-only subset of OpenAdapt's Windows input observer.

Derived from ``packages/capture/openadapt_capture/input_observer/windows.py`` in
``OpenAdaptAI/OpenAdapt`` at commit ``93b49f3``. MIT licensed; the upstream
LICENSE travels with this directory and the NOTICE records what changed.

**What this file keeps:** the two low-level hooks (``WH_KEYBOARD_LL`` and
``WH_MOUSE_LL``), the message-loop thread, the injected-input filter that reads
``LLKHF_INJECTED``/``LLKHF_LOWER_IL_INJECTED`` and
``LLMHF_INJECTED``/``LLMHF_LOWER_IL_INJECTED``, the hook teardown, and the
access-denied mapping.

**What this file removes, deliberately and completely:** the key identity
mapping (``_key_identity``), the scan-code and virtual-key reading, the keyboard
layout translation, the character translation thread, the modifier state
tracking, the mouse coordinates and buttons, and the event dataclasses
(``ObservedKey``, ``ObservedMouseButton``, ``ObservedMouseMove``,
``ObservedMouseScroll``). What remains is one callback with one string: the
class of event. There is no field, attribute or queue entry in this module that
can carry a key, a code, a character or a coordinate.

This is the D9 privacy contract enforced by subtraction: the data is never read,
so it cannot be leaked.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import threading
import time
from typing import Callable

# -- Win32 constants (winuser.h) -----------------------------------------

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0

WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_MOUSEHWHEEL = 0x020E
WM_USER = 0x0400
PM_NOREMOVE = 0x0000

LLKHF_INJECTED = 0x00000010
LLKHF_LOWER_IL_INJECTED = 0x00000002
LLMHF_INJECTED = 0x00000001
LLMHF_LOWER_IL_INJECTED = 0x00000002

ERROR_ACCESS_DENIED = 5
ERROR_PRIVILEGE_NOT_HELD = 1314

INJECTED_FLAGS_KEY = LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED
INJECTED_FLAGS_MOUSE = LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED


class InputObserverError(RuntimeError):
    """The observer could not start, or stopped with an error."""


class InputObserverUnavailableError(InputObserverError):
    """The hooks cannot be installed on this platform."""


class InputObserverPermissionError(InputObserverError):
    """The hooks were refused for permission or integrity reasons."""


# -- structures -----------------------------------------------------------
# Only the flags field is ever read. The rest exists so the cast is valid.


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.c_ulong),
        ("scanCode", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


# WINFUNCTYPE exists only on Windows. The fallback keeps this module importable
# on Linux so the suite can assert the privacy contract without a Windows box;
# the hooks themselves are never installed there.
_HOOK_FACTORY = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
HOOKPROC = _HOOK_FACTORY(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

#: The event classes this module can report. Nothing else crosses the callback.
EVENT_CLASSES = ("key", "mouse", "wheel")


class PresenceObserver:
    """Installs both hooks and calls back with an event class.

    ``on_event`` receives one of ``"key"``, ``"mouse"`` or ``"wheel"``. Injected
    input is filtered out before the callback, exactly as upstream does.
    """

    def __init__(self, on_event: Callable[[str], None], *,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if not sys.platform.startswith("win"):
            raise InputObserverUnavailableError(
                "the Windows input observer needs Windows"
            )
        self._on_event = on_event
        self._clock = clock
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._keyboard_hook: object | None = None
        self._mouse_hook: object | None = None
        self._callbacks: list[object] = []
        self.last_event_at: float | None = None

    # -- lifecycle --------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run, name="openadapt-presence", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=5):
            raise InputObserverError("the input observer did not start in time")
        if self._error is not None:
            raise self._translate(self._error)

    def stop(self) -> None:
        thread_id = self._thread_id
        if thread_id is None:
            return
        ctypes.windll.user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None
        self._thread_id = None

    def __enter__(self) -> "PresenceObserver":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    # -- internals --------------------------------------------------------

    def _translate(self, exc: BaseException) -> InputObserverError:
        code = getattr(exc, "winerror", None)
        if code in (ERROR_ACCESS_DENIED, ERROR_PRIVILEGE_NOT_HELD):
            return InputObserverPermissionError(
                "the operating system refused the input hooks"
            )
        return InputObserverError(f"the input observer failed: {exc!r}")

    def _report(self, kind: str) -> None:
        self.last_event_at = self._clock()
        try:
            self._on_event(kind)
        except BaseException:
            # A failing consumer must not take the hook down.
            pass

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        try:
            module = kernel32.GetModuleHandleW(None)
            keyboard = self._make_callback("key")
            mouse = self._make_callback("mouse")
            self._keyboard_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, keyboard, module, 0)
            if not self._keyboard_hook:
                raise ctypes.WinError()
            self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse, module, 0)
            if not self._mouse_hook:
                raise ctypes.WinError()
            self._ready.set()
            message = MSG()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
        except BaseException as exc:
            self._error = exc
            self._ready.set()
        finally:
            for hook in (self._keyboard_hook, self._mouse_hook):
                if hook:
                    try:
                        user32.UnhookWindowsHookEx(hook)
                    except BaseException:
                        pass
            self._keyboard_hook = None
            self._mouse_hook = None

    def _call_next(self, hook: object, code: int, wparam: int, lparam: int) -> int:
        return ctypes.windll.user32.CallNextHookEx(hook, code, wparam, lparam)

    def _make_callback(self, kind: str) -> object:
        def keyboard(code: int, wparam: int, lparam: int) -> int:
            if code == HC_ACTION and wparam in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
                payload = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                # The only field read: whether Windows marked this as injected.
                if not (payload.flags & INJECTED_FLAGS_KEY):
                    if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        self._report("key")
            return self._call_next(self._keyboard_hook, code, wparam, lparam)

        def mouse(code: int, wparam: int, lparam: int) -> int:
            if code == HC_ACTION:
                payload = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not (payload.flags & INJECTED_FLAGS_MOUSE):
                    if wparam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN,
                                  WM_XBUTTONDOWN):
                        self._report("mouse")
                    elif wparam in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                        self._report("wheel")
                    elif wparam == WM_MOUSEMOVE:
                        self._report("mouse")
            return self._call_next(self._mouse_hook, code, wparam, lparam)

        callback = HOOKPROC(keyboard if kind == "key" else mouse)
        self._callbacks.append(callback)  # keep the C callback alive
        return callback
