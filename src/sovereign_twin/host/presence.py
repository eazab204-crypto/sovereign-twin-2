"""Owner-presence detection, under D9's privacy contract (T5).

The activity source needs one thing from physical input: **was there any**? Not
what was typed, not which key, not where the pointer went. So the event this
module exposes is a monotonic timestamp and an event class, and nothing else can
be carried, because there is nowhere to put it:

    PresenceEvent(at=float, kind="key" | "mouse" | "wheel")

Two implementations sit behind the same adapter contract:

* ``HandwrittenPresenceAdapter`` - low-level Win32 hooks written here, stdlib and
  ctypes only, installed only while a grant is live.
* ``VendoredPresenceAdapter`` - the approved OpenAdapt subset, imported lazily
  from ``host/_vendor/openadapt_input``. It is D8's primary path; when the
  vendored package is absent, ``build_presence_adapter`` falls back to the
  handwritten detector and records that it did, which is the withdrawal path D8
  approved.

Nothing in this module logs, persists or returns key identity, key codes, scan
codes, text or coordinates beyond a motion flag.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol, runtime_checkable

from .config import PRESENCE_SOURCES
from .errors import HostUnavailable

#: The only event classes. An identity, a code or a coordinate would be a
#: different kind of value, and this type has no field for one.
EVENT_KINDS = ("key", "mouse", "wheel")

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
WM_MOUSEWHEEL = 0x020A


@dataclass(frozen=True)
class PresenceEvent:
    """One observed input event, reduced to what the grant needs.

    Deliberately three fields and no more. There is no ``vk``, no ``scan``, no
    ``text``, no ``x``/``y``: the type cannot carry them, so no later change can
    leak them by accident.
    """

    at: float
    kind: str

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise ValueError(f"unknown presence event kind {self.kind!r}")


@runtime_checkable
class PresenceAdapter(Protocol):
    """What the activity source needs from a detector."""

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def last_event_at(self) -> float | None: ...

    def events(self) -> tuple[PresenceEvent, ...]: ...


class NullPresenceAdapter:
    """No detector: presence is never observed, so nothing can revoke."""

    name = "none"

    def __init__(self) -> None:
        self._events: list[PresenceEvent] = []

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def last_event_at(self) -> float | None:
        return self._events[-1].at if self._events else None

    def events(self) -> tuple[PresenceEvent, ...]:
        return tuple(self._events)


class HandwrittenPresenceAdapter:
    """Low-level hooks that report presence and nothing else.

    The callback receives the raw ``KBDLLHOOKSTRUCT``/``MSLLHOOKSTRUCT`` and
    reads exactly one thing from it: which class of event it was. It never
    inspects ``vkCode``, ``scanCode``, ``flags`` or the pointer position, and it
    keeps a bounded ring of events rather than a log.
    """

    name = "handwritten"
    MAX_EVENTS = 64

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        if not sys.platform.startswith("win"):
            raise HostUnavailable(
                "the handwritten presence detector needs Windows; nothing is installed here"
            )
        self._clock = clock
        self._events: list[PresenceEvent] = []
        self._hooks: list[Any] = []
        self._lock = threading.Lock()
        self._callbacks: list[Any] = []

    # -- the adapter contract --------------------------------------------

    def start(self) -> None:
        if self._hooks:
            return
        user32 = ctypes.windll.user32
        for hook_id, kind in ((WH_KEYBOARD_LL, "key"), (WH_MOUSE_LL, "mouse")):
            callback = self._make_callback(kind)
            handle = user32.SetWindowsHookExW(hook_id, callback, None, 0)
            if not handle:
                self.stop()
                raise HostUnavailable("SetWindowsHookEx failed; no presence detector is running")
            self._callbacks.append(callback)
            self._hooks.append(handle)

    def stop(self) -> None:
        user32 = ctypes.windll.user32
        for handle in self._hooks:
            try:
                user32.UnhookWindowsHookEx(handle)
            except Exception:
                pass
        self._hooks.clear()
        self._callbacks.clear()

    def last_event_at(self) -> float | None:
        with self._lock:
            return self._events[-1].at if self._events else None

    def events(self) -> tuple[PresenceEvent, ...]:
        with self._lock:
            return tuple(self._events)

    # -- internals --------------------------------------------------------

    def _record(self, kind: str) -> None:
        with self._lock:
            self._events.append(PresenceEvent(at=self._clock(), kind=kind))
            if len(self._events) > self.MAX_EVENTS:
                del self._events[: len(self._events) - self.MAX_EVENTS]

    def _make_callback(self, kind: str) -> Any:
        user32 = ctypes.windll.user32
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

        def handler(code: int, wparam: int, lparam: int) -> int:
            if code >= 0:
                # The message tells us the class; the struct is never read.
                if kind == "key" and wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    self._record("key")
                elif kind == "mouse":
                    if wparam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
                        self._record("mouse")
                    elif wparam == WM_MOUSEWHEEL:
                        self._record("wheel")
            return user32.CallNextHookEx(None, code, wparam, lparam)

        return HOOKPROC(handler)


class VendoredPresenceAdapter:
    """The approved OpenAdapt subset, behind the same contract.

    Imported lazily and only here: the AST test ``test_vendored_import_boundary``
    enforces that ``_vendor`` is reachable from this module alone.
    """

    name = "observer"

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        try:
            from ._vendor.openadapt_input import PresenceObserver  # noqa: F401
        except Exception as exc:
            raise HostUnavailable(
                "the vendored presence observer is not present in this tree; "
                "use ST_HOST_PRESENCE_SOURCE=handwritten"
            ) from exc
        self._clock = clock
        self._observer: Any = None
        self._events: list[PresenceEvent] = []

    def start(self) -> None:
        from ._vendor.openadapt_input import (
            InputObserverError,
            PresenceObserver,
        )

        try:
            self._observer = PresenceObserver(on_event=self._on_event)
            self._observer.start()
        except InputObserverError as exc:
            # The vendor error is a host refusal by another name: the detector
            # could not be installed, and the caller decides what to do.
            raise HostUnavailable(f"the presence observer could not start: {exc}") from exc

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer = None

    def last_event_at(self) -> float | None:
        return self._events[-1].at if self._events else None

    def events(self) -> tuple[PresenceEvent, ...]:
        return tuple(self._events)

    def _on_event(self, kind: str) -> None:
        # The observer is required to call back with a class and nothing else.
        if kind not in EVENT_KINDS:
            kind = "mouse" if kind in ("move", "click") else "key"
        self._events.append(PresenceEvent(at=self._clock(), kind=kind))
        if len(self._events) > HandwrittenPresenceAdapter.MAX_EVENTS:
            del self._events[: len(self._events) - HandwrittenPresenceAdapter.MAX_EVENTS]


def build_presence_adapter(source: str, *, clock: Callable[[], float] = time.monotonic) -> PresenceAdapter:
    """Choose the detector the settings ask for, and never silently upgrade.

    ``observer`` means the vendored subset; when it is not in the tree the
    handwritten detector is used and the reason is carried on the adapter, so the
    ledger can record which detector actually ran.
    """
    if source not in PRESENCE_SOURCES:
        raise ValueError(f"unknown presence source {source!r}")
    if not sys.platform.startswith("win"):
        return NullPresenceAdapter()
    if source == "handwritten":
        return HandwrittenPresenceAdapter(clock=clock)
    try:
        return VendoredPresenceAdapter(clock=clock)
    except HostUnavailable as exc:
        adapter = HandwrittenPresenceAdapter(clock=clock)
        try:
            adapter.fallback_reason = str(exc)  # type: ignore[attr-defined]
        except AttributeError:  # an adapter that does not accept the note
            pass
        return adapter
