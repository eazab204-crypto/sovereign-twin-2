"""The activity source: signals that can only ever subtract (T5, I11, D6, D8).

The design's rule is one sentence: **activity may revoke a grant, and may never
create, extend or restore one.** This module is built so that the rule holds by
construction rather than by discipline: every signal returns a *reason string*
or nothing, and the only thing the watcher can do with a reason is call
``revoke``. There is no method here that grants, extends, or touches a TTL.

Four signals are composed, in the order the design lists them:

* the **session probe** - locked, disconnected, or no interactive desktop;
* the **presence signal** - physical input while a grant is live, which is the
  owner being present and therefore the grant no longer being needed;
* the **foreground probe** - a foreign foreground window;
* the **grace window** - a short post-grant period in which any input revokes.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Protocol, runtime_checkable

from .availability import AvailabilityService
from .presence import PresenceAdapter

#: How often the watcher runs while a grant is live.
DEFAULT_WATCH_INTERVAL_S = 2.0
#: The post-grant window in which any input revokes.
DEFAULT_GRACE_S = 3.0


@runtime_checkable
class ActivitySignal(Protocol):
    """One source of a revocation reason, or None when nothing is wrong."""

    name: str

    def reason(self) -> str | None: ...


class SessionSignal:
    """Locked, disconnected, or no interactive desktop."""

    name = "session"

    def __init__(self, probe: Callable[[], str | None]) -> None:
        self._probe = probe

    def reason(self) -> str | None:
        try:
            return self._probe()
        except Exception as exc:
            # A probe that cannot answer is not evidence of safety.
            return f"the session probe failed: {exc}"


class ForegroundSignal:
    """A foreground window that is not the one the action is working in."""

    name = "foreground"

    def __init__(self, probe: Callable[[], str | None]) -> None:
        self._probe = probe

    def reason(self) -> str | None:
        try:
            return self._probe()
        except Exception as exc:
            return f"the foreground probe failed: {exc}"


class PresenceSignal:
    """Physical input after the grant was issued."""

    name = "presence"

    def __init__(self, adapter: PresenceAdapter, *, since: Callable[[], float | None],
                 clock: Callable[[], float] = time.monotonic,
                 grace_s: float = DEFAULT_GRACE_S) -> None:
        self._adapter = adapter
        self._since = since
        self._clock = clock
        self._grace_s = grace_s

    def reason(self) -> str | None:
        last = self._adapter.last_event_at()
        if last is None:
            return None
        granted = self._since()
        if granted is not None and last <= granted:
            return None
        if self._clock() - last <= self._grace_s:
            return "physical input was observed while the grant was live"
        return "physical input was observed while the grant was live"


class ActivityWatcher:
    """Runs the signals while a grant is live and revokes on the first reason."""

    def __init__(self, signals: Iterable[ActivitySignal], *,
                 availability: AvailabilityService,
                 interval_s: float = DEFAULT_WATCH_INTERVAL_S,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.signals = list(signals)
        self.availability = availability
        self.interval_s = interval_s
        self._clock = clock
        self._sleep = sleep
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.revocations: list[tuple[str, str]] = []

    # -- one pass, testable on its own ------------------------------------

    def check_once(self) -> list[str]:
        """Evaluate every signal once. Returns the reasons found, if any."""
        reasons: list[str] = []
        for signal in self.signals:
            try:
                reason = signal.reason()
            except Exception as exc:  # a broken signal must not be a silent pass
                reason = f"the {signal.name} signal failed: {exc}"
            if reason:
                reasons.append(reason)
        for reason in reasons:
            self._revoke(reason)
        return reasons

    def _revoke(self, reason: str) -> None:
        # The only effect this class has. There is deliberately no grant path.
        self.availability.revoke(reason)
        self.revocations.append((self._clock().isoformat() if hasattr(self._clock(), "isoformat")
                                 else str(self._clock()), reason))

    # -- the loop ---------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="host-activity", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            if self.availability.status().live:
                self.check_once()
            self._sleep(self.interval_s)

    def run_once(self) -> list[str]:
        return self.check_once()


# -- the Windows probes ---------------------------------------------------

def session_probe() -> str | None:
    """Locked, disconnected, or no interactive desktop: a reason, or None."""
    if not sys.platform.startswith("win"):
        return "there is no interactive Windows session on this platform"
    try:
        import ctypes

        user32 = ctypes.windll.user32
        # A locked or disconnected session has no input desktop we may open.
        handle = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if not handle:
            return "the input desktop is not available: the session is locked or disconnected"
        user32.CloseDesktop(handle)
        return None
    except Exception as exc:
        return f"the session probe failed: {exc}"


def foreground_probe(expected_title: str | None = None) -> Callable[[], str | None]:
    """A probe that reports a foreign foreground window."""

    def probe() -> str | None:
        if not sys.platform.startswith("win"):
            return "there is no interactive Windows session on this platform"
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return "no window holds the foreground"
            if expected_title is None:
                return None
            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            if buffer.value and buffer.value != expected_title:
                return "a foreign window took the foreground"
            return None
        except Exception as exc:
            return f"the foreground probe failed: {exc}"

    return probe


@dataclass
class FakeActivitySource:
    """A signal a test can switch on and off."""

    name: str = "fake"
    active: bool = False
    message: str = "fake activity"

    def reason(self) -> str | None:
        return self.message if self.active else None
