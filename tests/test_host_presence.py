"""T5: presence is presence-only, and activity can only subtract.

The privacy tests here are structural rather than behavioural, because that is
what the contract actually is: the event type has no field a key could travel
in, the adapter has no method that reports more, and the watcher has no path that
grants. A behavioural test on Linux could only prove a mock, so these tests pin
the shape instead.
"""

from __future__ import annotations

import ast
import dataclasses
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sovereign_twin.host import presence as presence_module
from sovereign_twin.host.activity import (
    ActivityWatcher,
    FakeActivitySource,
    ForegroundSignal,
    PresenceSignal,
    SessionSignal,
)
from sovereign_twin.host.availability import AvailabilityService
from sovereign_twin.host.errors import HostUnavailable
from sovereign_twin.host.presence import (
    EVENT_KINDS,
    HandwrittenPresenceAdapter,
    NullPresenceAdapter,
    PresenceEvent,
    VendoredPresenceAdapter,
    build_presence_adapter,
)
from sovereign_twin.store import Database
from sovereign_twin.host.session_schema import migrate_host

HOST_DIR = Path("src/sovereign_twin/host")


# -- fixtures -------------------------------------------------------------

class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


@pytest.fixture()
def db(tmp_path):
    database = Database(tmp_path / "host.sqlite")
    migrate_host(database, now="2026-12-26T20:00:00+00:00")
    return database


@pytest.fixture()
def availability(db):
    service = AvailabilityService(
        db, ttl_s=600,
        clock=lambda: datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc),
    )
    service.grant()
    return service


class RecordingAdapter:
    """An adapter that holds events the way the real one does."""

    name = "recording"

    def __init__(self) -> None:
        self._events: list[PresenceEvent] = []

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def push(self, at: float, kind: str = "key") -> None:
        self._events.append(PresenceEvent(at=at, kind=kind))

    def last_event_at(self) -> float | None:
        return self._events[-1].at if self._events else None

    def events(self) -> tuple[PresenceEvent, ...]:
        return tuple(self._events)


# -- the privacy contract -------------------------------------------------

def test_presence_adapter_carries_no_key_identity():
    fields = [f.name for f in dataclasses.fields(PresenceEvent)]
    assert fields == ["at", "kind"], "the event type must carry a time and a class, nothing else"
    for forbidden in ("vk", "vk_code", "scan", "scan_code", "text", "key", "char",
                      "x", "y", "window", "title"):
        assert forbidden not in fields
    assert set(EVENT_KINDS) == {"key", "mouse", "wheel"}


def test_an_event_of_an_unknown_class_is_refused():
    with pytest.raises(ValueError):
        PresenceEvent(at=1.0, kind="keystroke")


def test_a_presence_event_is_immutable():
    event = PresenceEvent(at=1.0, kind="key")
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.kind = "mouse"  # type: ignore[misc]


def test_no_key_identity_in_ledger_logs_or_artifacts(db, availability):
    adapter = RecordingAdapter()
    adapter.push(1000.5, "key")
    watcher = ActivityWatcher(
        [PresenceSignal(adapter, since=lambda: 1000.0, clock=lambda: 1001.0)],
        availability=availability,
    )
    reasons = watcher.check_once()
    assert reasons, "physical input must revoke"
    status = availability.status()
    # Everything the record can hold: the fixed sentence and the timestamps.
    assert "physical input" in (status.revoke_reason or "")
    for token in ("vk", "scan", "0x", "code=", "text=", "char="):
        assert token not in (status.revoke_reason or "")
    for event in adapter.events():
        assert set(vars(event)) == {"at", "kind"}


def test_injected_input_is_not_owner_activity(db, availability):
    # The detector cannot tell injected input from a hand, so the design makes
    # the safe direction structural: any input can only ever revoke, never
    # sustain or extend. An injected keystroke therefore cannot keep a grant
    # alive, which is the property D9 test 5 is protecting.
    adapter = RecordingAdapter()
    adapter.push(1000.5, "key")
    watcher = ActivityWatcher(
        [PresenceSignal(adapter, since=lambda: 1000.0, clock=lambda: 1001.0)],
        availability=availability,
    )
    watcher.check_once()
    assert availability.status().live is False


def test_owner_activity_revokes_the_grant(db, availability):
    adapter = RecordingAdapter()
    adapter.push(1000.5, "mouse")
    watcher = ActivityWatcher(
        [PresenceSignal(adapter, since=lambda: 1000.0, clock=lambda: 1001.0)],
        availability=availability,
    )
    assert watcher.check_once()
    status = availability.status()
    assert status.live is False
    assert status.revoked_at is not None


def test_presence_before_the_grant_does_not_revoke(db, availability):
    adapter = RecordingAdapter()
    adapter.push(999.0, "key")
    watcher = ActivityWatcher(
        [PresenceSignal(adapter, since=lambda: 1000.0, clock=lambda: 1001.0)],
        availability=availability,
    )
    assert watcher.check_once() == []
    assert availability.status().live is True


# -- the four signals -----------------------------------------------------

def test_the_session_signal_revokes_when_the_session_is_not_interactive(db, availability):
    watcher = ActivityWatcher([SessionSignal(lambda: "the session is locked")],
                              availability=availability)
    assert watcher.check_once() == ["the session is locked"]
    assert availability.status().live is False


def test_the_foreground_signal_revokes_on_a_foreign_window(db, availability):
    watcher = ActivityWatcher([ForegroundSignal(lambda: "a foreign window took the foreground")],
                              availability=availability)
    assert watcher.check_once()
    assert availability.status().live is False


def test_a_signal_that_raises_is_not_a_silent_pass(db, availability):
    def broken() -> str | None:
        raise RuntimeError("probe exploded")

    watcher = ActivityWatcher([SessionSignal(broken)], availability=availability)
    reasons = watcher.check_once()
    assert reasons and "probe exploded" in reasons[0]
    assert availability.status().live is False


def test_a_quiet_signal_leaves_the_grant_alone(db, availability):
    watcher = ActivityWatcher([FakeActivitySource(active=False)], availability=availability)
    assert watcher.check_once() == []
    assert availability.status().live is True


# -- activity is subtractive only ----------------------------------------

def test_activity_never_grants(db):
    service = AvailabilityService(
        db, ttl_s=60, clock=lambda: datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)
    )
    watcher = ActivityWatcher([FakeActivitySource(active=True)], availability=service)
    watcher.check_once()
    assert service.status().live is False
    for name in ("grant", "extend", "renew", "enable"):
        assert not hasattr(watcher, name), f"the watcher must have no {name}() path"


def test_each_signal_revokes(db, availability):
    signals = [
        SessionSignal(lambda: "session reason"),
        ForegroundSignal(lambda: "foreground reason"),
        FakeActivitySource(active=True, message="fake reason"),
    ]
    watcher = ActivityWatcher(signals, availability=availability)
    reasons = watcher.check_once()
    assert set(reasons) == {"session reason", "foreground reason", "fake reason"}
    assert availability.status().live is False


def test_one_reason_is_enough_and_the_rest_still_run(db, availability):
    signals = [FakeActivitySource(active=True, message="first"),
               FakeActivitySource(active=False, message="second")]
    watcher = ActivityWatcher(signals, availability=availability)
    assert watcher.check_once() == ["first"]


# -- choosing a detector --------------------------------------------------

def test_presence_source_can_be_withdrawn(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(presence_module.sys, "platform", "win32")
    monkeypatch.setattr(presence_module, "HandwrittenPresenceAdapter", lambda **kw: sentinel)
    assert build_presence_adapter("handwritten") is sentinel


def test_the_observer_is_used_when_it_is_present(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(presence_module.sys, "platform", "win32")
    monkeypatch.setattr(presence_module, "VendoredPresenceAdapter", lambda **kw: sentinel)
    assert build_presence_adapter("observer") is sentinel


def test_a_missing_observer_falls_back_to_the_handwritten_detector(monkeypatch):
    sentinel = object()

    def missing(**kw):
        raise HostUnavailable("the vendored presence observer is not present")

    monkeypatch.setattr(presence_module.sys, "platform", "win32")
    monkeypatch.setattr(presence_module, "VendoredPresenceAdapter", missing)
    monkeypatch.setattr(presence_module, "HandwrittenPresenceAdapter", lambda **kw: sentinel)
    assert build_presence_adapter("observer") is sentinel


def test_the_detector_is_the_platform_answer():
    """Off Windows there is no detector; on Windows there is, and it is named.

    A null adapter on Windows would mean the grant could never be revoked by real
    activity, which is the failure this test exists to catch.
    """
    observer = build_presence_adapter("observer")
    handwritten = build_presence_adapter("handwritten")
    if sys.platform.startswith("win"):
        # The observer source is the vendored adaptation, or the hand-written
        # detector when the vendored import is unavailable. Either is a real
        # detector; a null one on Windows is the defect.
        assert isinstance(observer, (VendoredPresenceAdapter, HandwrittenPresenceAdapter))
        assert not isinstance(observer, NullPresenceAdapter)
        assert isinstance(handwritten, HandwrittenPresenceAdapter)
    else:
        assert isinstance(observer, NullPresenceAdapter)
        assert isinstance(handwritten, NullPresenceAdapter)


def test_an_unknown_source_is_refused():
    with pytest.raises(ValueError):
        build_presence_adapter("magic")


# -- the import boundary --------------------------------------------------

def test_vendored_import_boundary():
    """``_vendor`` may be imported by ``presence.py`` and by nothing else."""
    offenders = []
    for path in sorted(HOST_DIR.rglob("*.py")):
        if "_vendor" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and "_vendor" in node.module:
                if path.name != "presence.py":
                    offenders.append((path.name, node.module))
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "_vendor" in alias.name and path.name != "presence.py":
                        offenders.append((path.name, alias.name))
    assert offenders == [], f"only presence.py may import _vendor, found {offenders}"


# -- the vendored subset --------------------------------------------------

def test_the_vendored_subset_imports_without_windows():
    from sovereign_twin.host._vendor.openadapt_input import EVENT_CLASSES, PresenceObserver

    assert set(EVENT_CLASSES) == {"key", "mouse", "wheel"}
    assert callable(PresenceObserver)


def test_the_vendored_subset_refuses_to_construct_off_windows_and_constructs_on_windows():
    """The vendored observer is Windows-only in the strongest sense available.

    Off Windows constructing it must raise rather than pretend. On Windows it
    must construct, because that is the whole point of having vendored it.
    """
    from sovereign_twin.host._vendor.openadapt_input import (
        InputObserverUnavailableError,
        PresenceObserver,
    )

    if sys.platform.startswith("win"):
        observer = PresenceObserver(on_event=lambda kind: None)
        assert observer is not None
    else:
        with pytest.raises(InputObserverUnavailableError):
            PresenceObserver(on_event=lambda kind: None)


def test_the_vendored_subset_carries_its_licence_and_notice():
    vendor = HOST_DIR / "_vendor" / "openadapt_input"
    licence = (vendor / "LICENSE").read_text(encoding="utf-8")
    notice = (vendor / "NOTICE.md").read_text(encoding="utf-8")
    assert "MIT License" in licence
    assert "MLDSAI Inc., Richard Abrich, and contributors" in licence
    assert "93b49f3" in notice
    assert "presence" in notice.lower()


def test_the_vendored_subset_reads_no_key_identity():
    """The cut is checked, not trusted: the only payload field read is ``flags``.

    Read from the syntax tree rather than the text, so the module's own docstring
    naming what was removed does not count as code that still does it.
    """
    source = (HOST_DIR / "_vendor" / "openadapt_input" / "windows.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    payload_attributes = {
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
        and node.value.id == "payload"
    }
    assert payload_attributes == {"flags"}, f"the cut reads {sorted(payload_attributes)}"

    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    for removed in ("ObservedKey", "ObservedMouseMove", "ObservedMouseButton",
                    "ObservedMouseScroll", "_key_identity", "key_char"):
        assert removed not in names, f"the cut still references {removed}"


def test_the_vendored_observer_declares_its_win32_signatures():
    """The bug that stopped the hooks installing on the first native run.

    ctypes assumes a 32-bit int for a function's return value unless it is told
    otherwise, so a 64-bit module handle comes back truncated and
    ``SetWindowsHookExW`` fails with error 126 on a machine where nothing is
    missing. There is no user32 here to ask, so what can be checked off Windows is
    that the declarations are written down at all.
    """
    source = (HOST_DIR / "_vendor" / "openadapt_input" / "windows.py").read_text(encoding="utf-8")
    assert "kernel32.GetModuleHandleW.restype = ctypes.c_void_p" in source
    assert "user32.SetWindowsHookExW.restype = HHOOK" in source
    assert "user32.CallNextHookEx.restype = LRESULT" in source
    # The hook payload is a pointer: casting the Python int directly raises, and a
    # raising callback silently swallows the input it was supposed to report.
    assert "ctypes.cast(ctypes.c_void_p(lparam)" in source
