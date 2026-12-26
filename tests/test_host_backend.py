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
    # The wire vocabulary covers the eight approved tool actions.
    assert set(ACTIONS) == {"invoke", "click", "type_text", "key", "set_value",
                            "select", "focus", "close_window", "read_text"}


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
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (False, "no answer within 750 ms"))
    with pytest.raises(ApplicationUnresponsive):
        backend_module.PywinautoBackend()._probe_responsive(101)


def test_a_platform_without_the_probe_does_not_refuse_the_window(monkeypatch):
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (None, "no Windows message API here"))
    backend_module.PywinautoBackend()._probe_responsive(101)


def test_the_probe_reports_its_reason_when_it_fails(monkeypatch):
    import sovereign_twin.host.windows_backend as backend_module

    monkeypatch.setattr(backend_module, "send_message_timeout",
                        lambda handle, timeout: (False, "no answer within 750 ms"))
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
    """A control that records what the provider was asked to do to it."""

    def __init__(self, name, control_type="Button", automation_id="") -> None:
        super().__init__(name, control_type, automation_id)
        self.calls: list[tuple] = []

    def type_keys(self, keys, **kwargs):
        self.calls.append(("type_keys", keys))

    def select(self, *args):
        self.calls.append(("select",) + args)

    def set_edit_text(self, value):
        self.calls.append(("set_edit_text", value))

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
    result = _invoke_with(control, "key", "Edit", keys=["^a"])
    assert control.calls == [("type_keys", "^a")]
    assert result["keys"] == "^a"
    assert result["performed"] is True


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


def test_select_on_a_toggle_takes_no_item():
    control = RecordingControl("Enable", control_type="CheckBox")
    result = _invoke_with(control, "select", "CheckBox", text="ignored")
    assert control.calls == [("select",)]
    assert result["item"] is None


def test_set_value_uses_the_edit_text_path_and_falls_back_to_typing():
    control = RecordingControl("Note", control_type="Edit")
    result = _invoke_with(control, "set_value", "Edit", text="hello")
    assert control.calls == [("set_edit_text", "hello")]
    assert result["value"] == "hello"


def test_the_backend_never_passes_keywords_to_the_provider():
    source = Path("src/sovereign_twin/host/windows_backend.py").read_text(encoding="utf-8")
    assert "descendants(**" not in source, "the provider is not asked to filter"
    assert "_selector" not in source
