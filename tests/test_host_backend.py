"""T3: the provider seam, its caps, its error taxonomy, and its import boundary.

Everything here runs on Linux with no Windows package installed. The real
provider is exercised on Windows at T9; what these tests prove is that the seam
is the only way in, that a missing provider refuses rather than crashes, and
that identity comparison and error mapping behave as the design says.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from sovereign_twin.errors import SovereignError
from sovereign_twin.host.errors import (
    AccessDeniedByIntegrity,
    ApplicationUnresponsive,
    DesktopSuspect,
    HostError,
    HostTimeout,
    HostUnavailable,
    StaleRef,
)
from sovereign_twin.host.windows_backend import (
    ACTIONS,
    MAX_DEPTH,
    MAX_NODES,
    ElementIdentity,
    ElementNode,
    NullBackend,
    PywinautoBackend,
    Rect,
    TreeRead,
    WindowInfo,
    WindowsBackend,
    default_backend,
    select_match,
)


class FakeBackend:
    """A deterministic desktop: enough shape to test everything above the seam."""

    def __init__(self, *, windows: tuple[WindowInfo, ...] = (), max_depth: int = MAX_DEPTH,
                 max_nodes: int = MAX_NODES) -> None:
        self.windows = windows
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        self.elements: dict[int, list[ElementIdentity]] = {}
        self.calls: list[tuple[str, object]] = []

    def add_element(self, window_handle: int, identity: ElementIdentity) -> None:
        self.elements.setdefault(window_handle, []).append(identity)

    def window_state(self, window_handle: int) -> dict:
        return {"minimized": False, "maximized": False, "restored": True}

    def list_windows(self) -> tuple[WindowInfo, ...]:
        self.calls.append(("list_windows", None))
        return self.windows

    def read_tree(self, window_handle: int) -> TreeRead:
        self.calls.append(("read_tree", window_handle))
        if window_handle not in self.elements:
            raise StaleRef("no such window", handle=window_handle)
        nodes: list[ElementNode] = []
        count = 0
        truncated = False
        for identity in self.elements[window_handle]:
            if count >= self.max_nodes:
                truncated = True
                break
            count += 1
            nodes.append(ElementNode(identity=identity, depth=1, enabled=True))
        window = next((w for w in self.windows if w.handle == window_handle), None)
        if window is None:
            window = WindowInfo(window_handle, "fake", "FakeWindow", 1, Rect(), True, "fake")
        return TreeRead(window=window, nodes=tuple(nodes), node_count=count,
                        truncated=truncated, max_depth=self.max_depth, max_nodes=self.max_nodes)

    def resolve(self, window_handle: int, identity: ElementIdentity) -> ElementIdentity:
        self.calls.append(("resolve", identity))
        for candidate in self.elements.get(window_handle, []):
            if candidate == identity:
                return candidate
        raise StaleRef("the element is no longer present", handle=window_handle)

    def invoke(self, window_handle: int, identity: ElementIdentity, action: str, **kwargs):
        self.calls.append(("invoke", (identity, action)))
        if action not in ACTIONS:
            raise HostUnavailable(f"unknown action {action!r}")
        self.resolve(window_handle, identity)
        return {"action": action, "performed": True}

    def screenshot(self, window_handle: int) -> bytes:
        self.calls.append(("screenshot", window_handle))
        return b"\x89PNG\r\n\x1a\nfake"

    def launch(self, executable: str, args=()) -> WindowInfo:
        self.calls.append(("launch", executable))
        raise HostUnavailable("the fake backend does not launch real programs")


def _identity(name: str = "Save", **overrides) -> ElementIdentity:
    base = dict(window_handle=7, control_type="Button", automation_id="save",
                name=name, class_name="Button", rect=Rect(1, 2, 3, 4), runtime_id=None)
    base.update(overrides)
    return ElementIdentity(**base)


# -- the contract ---------------------------------------------------------

def test_both_implementations_satisfy_the_protocol():
    assert isinstance(NullBackend(), WindowsBackend)
    assert isinstance(FakeBackend(), WindowsBackend)


def test_the_protocol_has_exactly_the_six_approved_methods():
    for name in ("list_windows", "read_tree", "resolve", "invoke", "screenshot", "launch"):
        assert hasattr(WindowsBackend, name)
    # The wire vocabulary covers the eleven approved tool actions: the eight
    # original ones plus the three window-state actions the capability-completion
    # design added, each of which is verified by reading the state back.
    assert set(ACTIONS) == {"invoke", "click", "type_text", "key", "set_value",
                            "select", "focus", "close_window", "read_text",
                            "minimize", "maximize", "restore"}


def test_the_caps_are_positive_and_ordered():
    assert 1 <= MAX_DEPTH <= 32
    assert 1 <= MAX_NODES <= 5000


# -- the refusal path -----------------------------------------------------

@pytest.mark.parametrize("call", [
    lambda b: b.list_windows(),
    lambda b: b.read_tree(1),
    lambda b: b.resolve(1, _identity()),
    lambda b: b.invoke(1, _identity(), "click"),
    lambda b: b.screenshot(1),
    lambda b: b.launch("notepad.exe"),
])
def test_the_null_backend_refuses_every_method(call):
    with pytest.raises(HostUnavailable):
        call(NullBackend())


def test_the_null_backend_names_its_reason():
    with pytest.raises(HostUnavailable) as excinfo:
        NullBackend("host disabled").list_windows()
    assert "host disabled" in str(excinfo.value)


def test_the_default_backend_is_the_platform_answer():
    """Each platform gets its own correct answer, and neither is skipped.

    Off Windows there is no desktop to reach, so the default is a refusal. On
    Windows, where a desktop exists, the default is the real provider: returning
    the refusal there would be the defect this test would then catch.
    """
    backend = default_backend()
    if sys.platform.startswith("win"):
        assert PywinautoBackend.available() is True
        assert isinstance(backend, PywinautoBackend)
        assert not isinstance(backend, NullBackend)
    else:
        assert PywinautoBackend.available() is False
        assert isinstance(backend, NullBackend)
        with pytest.raises(HostUnavailable):
            backend.list_windows()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the Linux refusal path")
def test_the_real_provider_refuses_every_method_on_linux():
    backend = PywinautoBackend()
    assert PywinautoBackend.available() is False
    for call in (
        lambda: backend.list_windows(),
        lambda: backend.read_tree(1),
        lambda: backend.resolve(1, _identity()),
        lambda: backend.invoke(1, _identity(), "click"),
        lambda: backend.screenshot(1),
        lambda: backend.launch("notepad.exe"),
    ):
        with pytest.raises(HostUnavailable):
            call()


def test_an_unknown_pywinauto_backend_is_rejected():
    with pytest.raises(ValueError):
        PywinautoBackend(backend="uia2")


# -- identity and staleness ----------------------------------------------

def test_a_matching_identity_resolves():
    fake = FakeBackend()
    identity = _identity()
    fake.add_element(7, identity)
    assert fake.resolve(7, identity) == identity


def test_a_missing_element_raises_stale_ref():
    fake = FakeBackend()
    with pytest.raises(StaleRef):
        fake.resolve(7, _identity())


def test_identity_comparison_rejects_a_changed_name():
    current = _identity("Cancel")
    wanted = _identity("Save")
    assert PywinautoBackend._matches(current, wanted) is False


def test_identity_comparison_rejects_a_moved_element():
    current = _identity(rect=Rect(1, 2, 3, 4))
    wanted = _identity(rect=Rect(10, 20, 30, 40))
    assert PywinautoBackend._matches(current, wanted) is False


def test_identity_comparison_rejects_a_different_runtime_id():
    current = _identity(runtime_id=("42", "1"))
    wanted = _identity(runtime_id=("42", "2"))
    assert PywinautoBackend._matches(current, wanted) is False


def test_identity_comparison_accepts_an_unchanged_element():
    assert PywinautoBackend._matches(_identity(), _identity()) is True


def test_an_ambiguous_reference_is_refused_rather_than_guessed():
    identity = _identity()
    with pytest.raises(StaleRef) as excinfo:
        select_match([identity, identity], identity, 7)
    assert excinfo.value.detail["matches"] == 2


def test_an_absent_reference_is_refused():
    with pytest.raises(StaleRef):
        select_match([], _identity(), 7)


def test_exactly_one_match_is_returned():
    identity = _identity()
    other = _identity(name="Cancel", automation_id="cancel")
    assert select_match([other, identity], identity, 7) == identity


def test_the_caps_truncate_a_large_tree():
    fake = FakeBackend(max_nodes=2)
    for index in range(5):
        fake.add_element(7, _identity(name=f"n{index}", automation_id=f"a{index}"))
    read = fake.read_tree(7)
    assert read.node_count == 2
    assert read.truncated is True


def test_a_tree_read_carries_its_window_and_limits():
    window = WindowInfo(7, "Notepad", "Notepad", 42, Rect(0, 0, 100, 100), True, "uia")
    fake = FakeBackend(windows=(window,))
    fake.add_element(7, _identity())
    read = fake.read_tree(7)
    assert read.window.handle == 7
    assert read.max_depth == MAX_DEPTH and read.max_nodes == MAX_NODES


# -- error mapping --------------------------------------------------------

def test_provider_errors_map_onto_the_host_taxonomy():
    backend = PywinautoBackend()

    class ElementNotFoundError(Exception):
        pass

    class TimeoutError_(Exception):
        pass

    assert isinstance(backend._normalize(ElementNotFoundError("gone"), action="click"), StaleRef)
    assert isinstance(backend._normalize(TimeoutError_("slow"), action="click"), HostTimeout)
    assert isinstance(
        backend._normalize(Exception("E_ACCESSDENIED: denied"), action="click"),
        AccessDeniedByIntegrity,
    )
    assert isinstance(backend._normalize(Exception("something else"), action="click"), HostUnavailable)


def test_every_host_error_is_a_sovereign_error():
    for error in (HostUnavailable, StaleRef, AccessDeniedByIntegrity, HostTimeout,
                  ApplicationUnresponsive, DesktopSuspect):
        assert issubclass(error, SovereignError)
        assert issubclass(error, HostError)


def test_an_unresponsive_application_is_a_timeout():
    assert issubclass(ApplicationUnresponsive, HostTimeout)


def test_an_error_carries_its_detail():
    error = StaleRef("gone", handle=9, matches=2)
    assert error.detail == {"handle": 9, "matches": 2}


# -- the import boundary --------------------------------------------------

def test_importing_the_seam_does_not_require_a_windows_module():
    """The seam must be importable without a Windows module being loaded *by it*.

    Off Windows that means nothing Windows-shaped is in sys.modules at all. On
    Windows the packages are installed, so the assertion that means something is
    the one that matters there: importing the seam worked, and the provider it
    names is the one the platform has.
    """
    import sovereign_twin.host.windows_backend as seam

    windows_modules = {"win32api", "win32gui", "win32process", "win32job", "pywinauto", "comtypes"}
    if sys.platform.startswith("win"):
        assert seam.PywinautoBackend.available() is True
    else:
        assert not windows_modules & set(sys.modules)


# -- the responsiveness probe (what the first native run caught) -----------

def test_a_healthy_window_passes_the_probe(monkeypatch):
    """The probe asks Windows whether it answered, not what the message returned.

    WM_NULL is defined to return 0. Reading the message result therefore marked
    every healthy window as hung, which is exactly what the first native run
    reported for six tests.
    """
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (True, "answered within 750 ms"))
    backend_module.PywinautoBackend()._probe_responsive(101)


def test_a_hung_window_fails_the_probe(monkeypatch):
    """A missed budget plus Windows saying "hung" is a refusal, as before."""
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (False, "no answer within 750 ms"))
    monkeypatch.setattr(backend_module, "window_is_hung",
                        lambda handle: (True, "Windows reports the window as not responding"))
    with pytest.raises(ApplicationUnresponsive) as excinfo:
        backend_module.PywinautoBackend()._probe_responsive(101)
    assert "hung" in str(excinfo.value)


def _miss_then_answer():
    """The first probe misses, the next one answers: a window that was busy."""
    calls = {"n": 0}

    def probe(handle, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            return False, "no answer within 2000 ms"
        return True, "answered within 2000 ms"

    return probe


def test_a_busy_window_that_windows_calls_responsive_is_not_refused(monkeypatch):
    """A missed budget on its own is not a verdict.

    The window missed a budget of ours, Windows says it is responding, and it
    answers on the next ask: that is a busy window, and refusing it made a native
    test fail three times on a loaded runner. It is allowed, and the fact is
    returned so the caller records it.
    """
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout", _miss_then_answer())
    monkeypatch.setattr(backend_module, "window_is_hung",
                        lambda handle: (False, "Windows reports the window as responding"))
    probe = backend_module.PywinautoBackend()._probe_responsive(101)
    assert probe["busy"] is True
    assert "responding" in probe["hung_check"]
    assert "busy, not hung" in probe["note"]


def test_the_busy_case_and_the_hung_case_do_not_read_the_same(monkeypatch):
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout", _miss_then_answer())
    monkeypatch.setattr(backend_module, "window_is_hung",
                        lambda handle: (False, "Windows reports the window as responding"))
    busy = backend_module.PywinautoBackend()._probe_responsive(101)

    monkeypatch.setattr(backend_module, "send_message_timeout", _miss_then_answer())
    monkeypatch.setattr(backend_module, "window_is_hung",
                        lambda handle: (True, "Windows reports the window as not responding"))
    with pytest.raises(ApplicationUnresponsive) as excinfo:
        backend_module.PywinautoBackend()._probe_responsive(101)
    hung = excinfo.value

    assert "hung" in str(hung)
    assert "busy" not in str(hung)
    assert busy["note"] not in str(hung)


def test_a_window_that_never_answers_is_refused_even_without_a_hung_verdict(monkeypatch):
    """Neither an answer nor a hung verdict: refused as unresponsive.

    This is the case that a hung verdict alone would miss. Windows forms its
    verdict on its own timer, so a window whose thread has stopped pumping can
    spend a moment not yet called hung; the refusal must not wait on that, and it
    must not turn into an obscure provider failure either.
    """
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (False, "no answer within 2000 ms"))
    monkeypatch.setattr(backend_module, "window_is_hung",
                        lambda handle: (False, "Windows reports the window as responding"))
    monkeypatch.setattr(backend_module, "RESPONSIVE_FOLLOW_UP_MS", 0)
    with pytest.raises(ApplicationUnresponsive) as excinfo:
        backend_module.PywinautoBackend()._probe_responsive(101)
    assert "unresponsive" in str(excinfo.value)


def test_an_unanswerable_hung_check_still_refuses(monkeypatch):
    """An unanswerable question is not permission."""
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (False, "no answer within 750 ms"))
    monkeypatch.setattr(backend_module, "window_is_hung",
                        lambda handle: (None, "the hung-window query failed"))
    with pytest.raises(ApplicationUnresponsive) as excinfo:
        backend_module.PywinautoBackend()._probe_responsive(101)
    assert "could not say whether it is hung" in str(excinfo.value)


def test_a_healthy_window_returns_no_probe_note(monkeypatch):
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (True, "answered within 750 ms"))
    assert backend_module.PywinautoBackend()._probe_responsive(101) is None


def test_a_platform_without_the_probe_does_not_refuse_the_window(monkeypatch):
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (None, "no Windows message API here"))
    backend_module.PywinautoBackend()._probe_responsive(101)


def test_the_probe_reports_its_reason_when_it_fails(monkeypatch):
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (False, "no answer within 750 ms"))
    monkeypatch.setattr(backend_module, "window_is_hung",
                        lambda handle: (True, "Windows reports the window as not responding"))
    with pytest.raises(ApplicationUnresponsive) as excinfo:
        backend_module.PywinautoBackend()._probe_responsive(101)
    assert "750" in excinfo.value.detail.get("detail", "")


# -- the enumeration does not depend on provider keywords ------------------
#
# Sixth native run: IUIA.build_condition() got an unexpected keyword argument
# 'auto_id'. Chasing the right keyword per pywinauto release would couple the host
# to a version it cannot pin, so the filter is done in Python against our own
# identity fields. This test uses a wrapper that accepts no keyword arguments at
# all, which is the strictest version of the constraint.

class NoKeywordWrapper:
    def __init__(self, controls) -> None:
        self._controls = controls

    def descendants(self):                      # deliberately takes no **kwargs
        return list(self._controls)


class FakeInfo:
    def __init__(self, name: str, control_type: str, automation_id: str) -> None:
        self.name = name
        self.control_type = control_type
        self.automation_id = automation_id
        self.class_name = "Button"
        self.runtime_id = ("1", "2")
        self.rectangle = None


class FakeControl:
    """element_info is an attribute, as it is on a real pywinauto wrapper."""

    def __init__(self, name, control_type="Button", automation_id="") -> None:
        self.element_info = FakeInfo(name, control_type, automation_id)

    def window_text(self):
        return self.element_info.name


def test_resolve_filters_in_python_without_provider_keywords():
    backend = PywinautoBackend()
    backend._require = lambda: None                 # noqa: SLF001 - the seam under test
    wrapper = NoKeywordWrapper([FakeControl("Cancel"), FakeControl("OK")])
    backend._connect = lambda handle: wrapper       # noqa: SLF001
    wanted = ElementIdentity(window_handle=101, control_type="Button", automation_id="",
                             name="OK", class_name="Button", rect=Rect(),
                             runtime_id=("1", "2"))
    found = backend.resolve(101, wanted)
    assert found.name == "OK"


class RecordingControl(FakeControl):
    """A control that records what the provider was asked to do to it.

    It models the *effect* as well as the call, because a control that records a
    call and changes nothing is exactly the false receipt these tests exist to
    catch: ``select`` sets the value it was given, ``toggle`` flips a state, and
    ``window_text`` reports what the control now holds.
    """

    def __init__(self, name, control_type="Button", automation_id="") -> None:
        super().__init__(name, control_type, automation_id)
        self.calls: list[tuple] = []
        self.value = ""
        self.toggled = False

    def type_keys(self, keys, **kwargs):
        self.calls.append(("type_keys", keys))
        if str(keys).strip().lower() in {"^a", "^{a}"}:
            # Model the effect: a shortcut that reached the control selected what
            # it held. A control that records the call and changes nothing is the
            # false receipt these tests exist to catch.
            self.selected = self.value

    def selected_text(self):
        return getattr(self, "selected", "")

    def select(self, *args):
        self.calls.append(("select",) + args)
        if args:
            self.value = str(args[0])

    def toggle(self):
        self.calls.append(("toggle",))
        self.toggled = not self.toggled

    def get_toggle_state(self):
        return 1 if self.toggled else 0

    def get_value(self):
        return self.value

    def window_text(self):
        return self.value or self.element_info.name

    def set_edit_text(self, value):
        self.calls.append(("set_edit_text", value))
        self.value = value

    def set_focus(self):
        self.calls.append(("set_focus",))

    def click_input(self):
        self.calls.append(("click_input",))

    def invoke(self):
        self.calls.append(("invoke",))


def _invoke_with(control, action, identity_type=None, **kwargs):
    backend = PywinautoBackend()
    backend._require = lambda: None                  # noqa: SLF001 - the seam under test
    backend._probe_responsive = lambda handle: None  # noqa: SLF001
    backend._connect = lambda handle: NoKeywordWrapper([control])  # noqa: SLF001
    identity = ElementIdentity(window_handle=101, control_type=identity_type or "Button",
                               automation_id="", name=control.element_info.name,
                               class_name="Button", rect=Rect(), runtime_id=("1", "2"))
    return backend.invoke(101, identity, action, **kwargs)


def test_keypress_joins_the_key_list_into_one_sequence():
    # The tool schema sends a list; the provider takes one sequence. Stringifying
    # the list typed the literal text "['^a']" and reported success.
    control = RecordingControl("Note", control_type="Edit")
    control.value = "abc"
    result = _invoke_with(control, "key", "Edit", keys=["^a"])
    assert control.calls == [("type_keys", "^a")]
    assert result["keys"] == "^a"
    assert result["performed"] is True
    assert result["selection"] == "abc", "the shortcut's effect is read back, not assumed"


def test_keypress_with_no_keys_is_refused_rather_than_sending_nothing():
    control = RecordingControl("Note", control_type="Edit")
    with pytest.raises(HostUnavailable) as excinfo:
        _invoke_with(control, "key", "Edit", keys=[])
    assert "at least one key" in str(excinfo.value)
    assert control.calls == []


def test_select_on_an_item_control_passes_the_item():
    control = RecordingControl("Choice", control_type="ComboBox")
    result = _invoke_with(control, "select", "ComboBox", text="Banana")
    assert control.calls == [("select", "Banana")]
    assert result["item"] == "Banana"
    assert result["verified"] == "Banana"


def test_select_on_a_toggle_uses_the_toggle_pattern():
    # A check box exposes Toggle, not SelectionItem. Asking it for SelectionItem
    # raised NoPatternInterfaceError on the first native run of this action.
    control = RecordingControl("Enable", control_type="CheckBox")
    result = _invoke_with(control, "select", "CheckBox", text="ignored")
    assert control.calls == [("toggle",)]
    assert control.toggled is True
    assert result["verified"] == 1


def test_select_refuses_when_the_control_did_not_change():
    # The false receipt this action produced natively: dispatched, no error,
    # nothing selected. It is now a refusal that names both values.
    class DeafCombo(RecordingControl):
        def select(self, *args):
            self.calls.append(("select",) + args)      # records, changes nothing

    control = DeafCombo("Choice", control_type="ComboBox")
    with pytest.raises(HostUnavailable) as excinfo:
        _invoke_with(control, "select", "ComboBox", text="Banana")
    assert "without changing the control" in str(excinfo.value)
    assert excinfo.value.detail["wanted"] == "Banana"


def test_select_falls_back_to_the_item_list_when_the_direct_call_does_nothing():
    class CollapsedCombo(RecordingControl):
        def __init__(self):
            super().__init__("Choice", control_type="ComboBox")
            combo = self

            class Item(RecordingControl):
                def select(self, *args):
                    self.calls.append(("select",) + args)
                    combo.value = self.element_info.name     # as a real combo does

            self.item = Item("Banana", control_type="ListItem")

        def select(self, *args):
            self.calls.append(("select",) + args)      # a collapsed combo: no effect

        def expand(self):
            self.calls.append(("expand",))

        def collapse(self):
            self.calls.append(("collapse",))

        def items(self):
            return [self.item]

    control = CollapsedCombo()
    result = _invoke_with(control, "select", "ComboBox", text="Banana")
    assert ("expand",) in control.calls
    assert ("select",) in control.item.calls
    assert result["verified"] == "Banana"


def test_close_window_does_not_resolve_an_element_first():
    # Closing is a window operation: resolving a control the close is about to
    # destroy failed as a stale reference before the close was sent.
    class ClosingWindow:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    window = ClosingWindow()
    backend = PywinautoBackend()
    backend._require = lambda: None                  # noqa: SLF001
    backend._probe_responsive = lambda handle: None  # noqa: SLF001
    backend._connect = lambda handle: window         # noqa: SLF001
    identity = ElementIdentity(window_handle=101, control_type="", automation_id="",
                               name="Nowhere", class_name="", rect=Rect(), runtime_id=None)
    result = backend.invoke(101, identity, "close_window")
    assert window.closed is True
    assert result["performed"] is True


def test_launch_returns_the_window_the_started_process_opens(monkeypatch):
    # Not Application.start(): that waits for input idle and refuses a child that is
    # not a GUI process yet, which is exactly what python.exe running a module is.
    import subprocess

    class Process:
        pid = 4321
        returncode = None

        def poll(self):
            return None

    started = {}

    def fake_popen(command, **kwargs):
        started["command"] = command
        return Process()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    # The window poll with a stand-in process: containment is off, because a
    # contained launch starts a real process by design and would ignore the stand-in.
    backend = PywinautoBackend(contain_launches=False)
    backend._require = lambda: None                  # noqa: SLF001
    backend.list_windows = lambda: [                 # noqa: SLF001
        WindowInfo(handle=7, title="Test App", class_name="C", process_id=4321,
                   rect=Rect(), visible=True, backend="uia"),
        WindowInfo(handle=8, title="Something Else", class_name="C", process_id=99,
                   rect=Rect(), visible=True, backend="uia"),
    ]
    window = backend.launch("python.exe", ["-m", "sovereign_twin.host.test_app"])
    assert window.handle == 7 and window.process_id == 4321
    assert started["command"] == ["python.exe", "-m", "sovereign_twin.host.test_app"]


def test_launch_refuses_when_the_process_exits_without_a_window(monkeypatch):
    import subprocess

    class Dead:
        pid = 4321
        returncode = 3

        def poll(self):
            return 3

    monkeypatch.setattr(subprocess, "Popen", lambda command, **kwargs: Dead())
    backend = PywinautoBackend(contain_launches=False)
    backend._require = lambda: None                  # noqa: SLF001
    backend.list_windows = lambda: []                # noqa: SLF001
    with pytest.raises(HostUnavailable) as excinfo:
        backend.launch("python.exe", [], timeout_s=1.0)
    assert "exited before opening a window" in str(excinfo.value)
    assert excinfo.value.detail["exit_code"] == 3


def test_launch_times_out_when_no_window_ever_appears(monkeypatch):
    import subprocess

    class Alive:
        pid = 4321
        returncode = None

        def poll(self):
            return None

    monkeypatch.setattr(subprocess, "Popen", lambda command, **kwargs: Alive())
    backend = PywinautoBackend(contain_launches=False)
    backend._require = lambda: None                  # noqa: SLF001
    backend.list_windows = lambda: []                # noqa: SLF001
    with pytest.raises(HostTimeout) as excinfo:
        backend.launch("python.exe", [], timeout_s=0.3)
    assert "no window owned by pid" in str(excinfo.value)


def test_reading_a_combo_box_returns_its_selection_not_its_label():
    # A dropdown-list combo has no get_value() and its window_text() is the label
    # beside it, so a verifier reading it that way sees "Choice" and reports a
    # working selection as a failure.
    class Combo(RecordingControl):
        def get_value(self):
            raise AttributeError("no ValuePattern on a dropdown list")

        def selected_text(self):
            return self.value

        def window_text(self):
            return "Choice"

    control = Combo("Choice", control_type="ComboBox")
    control.value = "Banana"
    result = _invoke_with(control, "read_text", "ComboBox")
    assert result["value"] == "Banana"


def test_the_backend_never_passes_keywords_to_the_provider():
    source = Path("src/sovereign_twin/host/windows_backend.py").read_text(encoding="utf-8")
    assert "descendants(**" not in source, "the provider is not asked to filter"
    assert "_selector" not in source


# -- the launch loop's two mechanisms --------------------------------------

def test_a_descendant_that_started_after_the_launch_is_in_the_set():
    """The mechanism the launch loop needs: a child that owns the window.

    On the owner's machine the launched process was pid 1184 and the window
    belonged to pid 13400, a process 1184 had spawned; matching only the launched
    pid timed out on a window that was already on screen.
    """
    import subprocess
    import sys
    import time

    from sovereign_twin.host.windows_backend import _descendants_of

    parent = subprocess.Popen(
        [sys.executable, "-c",
         "import subprocess, sys, time; "
         "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
         "print(child.pid, flush=True); time.sleep(30)"],
        stdout=subprocess.PIPE,
    )
    try:
        import psutil

        # The bound is the launched process's own create_time, the same clock
        # source psutil reports for its children, not a wall clock read here.
        started_at = psutil.Process(parent.pid).create_time()
        child = int(parent.stdout.readline().decode().strip())
        assert child in _descendants_of(parent.pid, started_at)
    finally:
        parent.kill()
        parent.wait(timeout=20)


def test_a_process_that_existed_before_the_launch_is_never_a_descendant():
    """The bound against a recycled pid: an older process cannot be a descendant."""
    import subprocess
    import sys
    import time

    from sovereign_twin.host.windows_backend import _descendants_of

    older = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    parent = subprocess.Popen(
        [sys.executable, "-c",
         "import subprocess, sys, time; "
         "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
         "print(child.pid, flush=True); time.sleep(30)"],
        stdout=subprocess.PIPE,
    )
    try:
        import psutil

        started_at = psutil.Process(parent.pid).create_time()
        child = int(parent.stdout.readline().decode().strip())
        found = _descendants_of(parent.pid, started_at)
        assert child in found, (child, found)
        assert older.pid not in found
    finally:
        for process in (parent, older):
            process.kill()
            process.wait(timeout=20)


def test_a_typed_text_that_did_not_land_is_refused():
    """A lost keystroke used to be reported as success; now it is a refusal."""
    from sovereign_twin.host.errors import HostUnavailable
    from sovereign_twin.host.windows_backend import _require_the_text_landed

    with pytest.raises(HostUnavailable, match="did not land"):
        _require_the_text_landed("abc", "abc", "X")
    with pytest.raises(HostUnavailable, match="did not land"):
        _require_the_text_landed("abc", "abcX", "Z")


def test_a_typed_text_that_landed_is_accepted():
    from sovereign_twin.host.windows_backend import _require_the_text_landed

    _require_the_text_landed("", "X", "X")
    _require_the_text_landed("abc", "X", "X")
    _require_the_text_landed("abc", "abcX", "X")
    _require_the_text_landed(None, "whatever", "X")
    _require_the_text_landed("abc", None, "X")


def test_the_read_back_reads_the_value_not_the_label():
    """A UIA edit's window_text is its Name, which is the label beside it.

    Reading that first made a text that landed look like a text that never
    arrived, which is how a correct action was reported as a refusal.
    """
    from sovereign_twin.host.windows_backend import _control_text

    class UiaEdit:
        def get_value(self):
            return "typed"

        def window_text(self):
            return "Note"

    assert _control_text(UiaEdit()) == "typed"

    class NoValue:
        def get_value(self):
            raise RuntimeError("no value pattern")

        def window_text(self):
            return "abc"

    assert _control_text(NoValue()) == "abc"


# -- a shortcut that changed nothing is not a success ----------------------

def test_a_select_all_that_selected_is_trusted():
    from sovereign_twin.host.windows_backend import _ensure_selection

    assert _ensure_selection(object(), "^a", "abc") == "abc"


def test_a_select_all_that_selected_nothing_is_driven_through_the_control():
    """The owner's machine: Ctrl+A arrived, selected nothing, and X was appended.

    When the keystroke does not select, the control's own interface does it, so
    the replacement replaces rather than appends.
    """
    from sovereign_twin.host.windows_backend import _ensure_selection

    class Range:
        def __init__(self):
            self.selected = False

        def select(self):
            self.selected = True

    class Control:
        def __init__(self):
            self.range = Range()

        def text_range(self):
            return self.range

        def selected_text(self):
            return "abc" if self.range.selected else ""

    control = Control()
    assert _ensure_selection(control, "^a", "") == "abc"
    assert control.range.selected is True


def test_a_select_all_that_cannot_be_driven_is_refused():
    from sovereign_twin.host.errors import HostUnavailable
    from sovereign_twin.host.windows_backend import _ensure_selection

    with pytest.raises(HostUnavailable, match="selected nothing"):
        _ensure_selection(object(), "^a", "")


def test_a_plain_key_is_not_held_to_the_select_all_rule():
    from sovereign_twin.host.windows_backend import _ensure_selection

    assert _ensure_selection(object(), "{ENTER}", None) is None


# -- a dispatch that could not have worked is refused ----------------------

def _clickable(**flags):
    """A control whose readers report what the test says, not the default."""
    control = RecordingControl("OK", control_type="Button")
    for name, value in flags.items():
        setattr(control, name, value if callable(value) else (lambda value=value: value))
    return control


def test_a_click_on_a_disabled_control_is_refused_before_it_is_sent():
    control = _clickable(is_enabled=False)
    with pytest.raises(HostUnavailable, match="not enabled"):
        _invoke_with(control, "click")
    assert control.calls == [], "a refused click must not be dispatched"


def test_a_click_on_an_invisible_control_is_refused():
    control = _clickable(is_visible=False)
    with pytest.raises(HostUnavailable, match="not visible"):
        _invoke_with(control, "click")
    assert control.calls == []


def test_an_invoke_on_a_disabled_control_is_refused():
    control = _clickable(is_enabled=False)
    with pytest.raises(HostUnavailable, match="not enabled"):
        _invoke_with(control, "invoke")
    assert control.calls == []


def test_a_click_on_a_control_that_reports_nothing_still_works():
    control = _clickable()
    result = _invoke_with(control, "click")
    assert control.calls == [("click_input",)]
    assert result["performed"] is True
    assert "preconditions" in result["verified"] or result["verified"]


def test_focus_is_refused_when_the_control_did_not_take_it():
    control = _clickable(has_keyboard_focus=lambda: False)
    with pytest.raises(HostUnavailable, match="did not take the keyboard focus"):
        _invoke_with(control, "focus")


def test_focus_is_accepted_and_recorded_when_the_control_took_it():
    control = _clickable(has_keyboard_focus=lambda: True)
    result = _invoke_with(control, "focus")
    assert result["focus_verified"] is True
    assert control.calls == [("set_focus",)]


def test_focus_without_a_reader_claims_nothing():
    control = _clickable()
    result = _invoke_with(control, "focus")
    assert result["focus_verified"] is None


def test_the_foreground_check_does_not_refuse_a_window_it_cannot_see():
    """A CI runner has no foreground window; a refusal there would be the check failing."""
    from sovereign_twin.host.windows_backend import is_foreground

    # Not a real window handle: the question cannot be answered, so nothing is
    # claimed and nothing is refused.
    assert is_foreground(101) is True
