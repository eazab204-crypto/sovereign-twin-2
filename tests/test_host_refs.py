"""T4: references name one element, and refuse when it is not that element.

The property under test is the plan's acceptance sentence: an action can never
be sent to an element that is not the one that was read. The last test in this
file mutates the desktop between the read and the act and asserts the refusal.
"""

from __future__ import annotations

import pytest

from sovereign_twin.host.errors import StaleRef
from sovereign_twin.host.windows_backend import (
    ElementIdentity,
    Rect,
    TreeRead,
    WindowInfo,
)
from sovereign_twin.host.windows_refs import (
    REF_HEX_LENGTH,
    REF_PREFIX,
    RefRegistry,
    is_ref,
    make_ref,
    ref_hash,
    ref_material,
)

WINDOW = WindowInfo(7, "Notepad", "Notepad", 42, Rect(0, 0, 800, 600), True, "uia")


class StubBackend:
    """A desktop that can be mutated between a read and an act."""

    def __init__(self, identities: list[ElementIdentity]) -> None:
        self.identities = identities
        self.resolve_calls: list[ElementIdentity] = []

    def resolve(self, window_handle: int, identity: ElementIdentity) -> ElementIdentity:
        self.resolve_calls.append(identity)
        if identity in self.identities:
            return identity
        raise StaleRef("the element is no longer present", handle=window_handle)


def _identity(name: str = "Save", **overrides) -> ElementIdentity:
    base = dict(window_handle=7, control_type="Button", automation_id="save",
                name=name, class_name="Button", rect=Rect(1, 2, 3, 4), runtime_id=None)
    base.update(overrides)
    return ElementIdentity(**base)


# -- shape and opacity ----------------------------------------------------

def test_a_reference_has_the_documented_shape():
    ref = make_ref(_identity())
    assert ref.startswith(REF_PREFIX)
    assert len(ref) == len(REF_PREFIX) + REF_HEX_LENGTH
    assert is_ref(ref)


@pytest.mark.parametrize("value", ["", "r", "r123", "x" + "0" * 16, "r" + "z" * 16,
                                   "r" + "0" * 15, "r" + "0" * 17, None, 12])
def test_a_malformed_reference_is_not_a_reference(value):
    assert is_ref(value) is False


def test_a_reference_does_not_carry_the_element_name():
    identity = _identity("Delete everything")
    ref = make_ref(identity)
    body = ref[len(REF_PREFIX):]
    assert all(ch in "0123456789abcdef" for ch in body)
    assert "Delete" not in ref and "delete" not in ref


# -- stability and sensitivity -------------------------------------------

def test_the_same_element_always_hashes_the_same():
    assert make_ref(_identity()) == make_ref(_identity())
    assert ref_hash(_identity()) == ref_hash(_identity())


def test_a_changed_rectangle_changes_the_reference():
    assert make_ref(_identity(rect=Rect(1, 2, 3, 4))) != make_ref(_identity(rect=Rect(1, 2, 3, 5)))


def test_a_changed_name_changes_the_reference():
    assert make_ref(_identity("Save")) != make_ref(_identity("Save as"))


def test_a_changed_runtime_id_changes_the_reference():
    assert make_ref(_identity(runtime_id=("42", "1"))) != make_ref(_identity(runtime_id=("42", "2")))


def test_a_changed_control_type_changes_the_reference():
    assert make_ref(_identity(control_type="Button")) != make_ref(_identity(control_type="Edit"))


# -- the registry ---------------------------------------------------------

def test_registering_issues_a_reference_that_resolves_back():
    registry = RefRegistry()
    identity = _identity()
    ref = registry.register("task-a", identity, WINDOW)
    assert ref is not None and is_ref(ref)
    entry = registry.lookup("task-a", ref)
    assert entry.identity == identity
    assert entry.window == WINDOW


def test_a_reference_from_one_task_is_refused_in_another():
    registry = RefRegistry()
    ref = registry.register("task-a", _identity())
    with pytest.raises(StaleRef) as excinfo:
        registry.lookup("task-b", ref)
    assert "another task" in str(excinfo.value)


def test_an_unknown_reference_is_refused():
    with pytest.raises(StaleRef):
        RefRegistry().lookup("task-a", make_ref(_identity()))


def test_a_malformed_reference_is_refused_at_lookup():
    with pytest.raises(StaleRef):
        RefRegistry().lookup("task-a", "not-a-ref")


def test_two_indistinguishable_elements_are_both_refused():
    # Ambiguity is a property of a read, so it is decided where the whole read is
    # visible. Two elements that cannot be told apart in one read: neither gets a
    # reference, and the slot they share is unusable for the task.
    registry = RefRegistry()
    twin = _identity()
    issued = registry.register_tree("task-a", WINDOW, [twin, twin])
    assert issued == {}, "neither of two indistinguishable elements may be usable"
    with pytest.raises(StaleRef) as excinfo:
        registry.lookup("task-a", make_ref(twin))
    assert "ambiguous" in str(excinfo.value)
    assert "ambiguous" in registry.refusal_reason("task-a", twin)


def test_reading_the_same_window_twice_keeps_its_references():
    # The tenth native run: every second read of a window poisoned its own
    # references, so a read could never be followed by an action.
    registry = RefRegistry()
    identities = [_identity("Save"), _identity("Cancel", automation_id="cancel")]
    first = registry.register_tree("task-a", WINDOW, identities)
    second = registry.register_tree("task-a", WINDOW, identities)
    third = registry.register_tree("task-a", WINDOW, identities)
    assert first == second == third
    assert set(first.values()) == {"Save", "Cancel"}
    assert registry.lookup("task-a", make_ref(identities[0])).identity == identities[0]


def test_registering_the_same_element_again_keeps_its_reference():
    registry = RefRegistry()
    identity = _identity()
    first = registry.register("task-a", identity, WINDOW)
    assert first is not None
    assert registry.register("task-a", identity, WINDOW) == first


def test_ambiguity_clears_when_a_later_read_is_unambiguous():
    # One element closing must not leave the survivor permanently unusable.
    registry = RefRegistry()
    twin = _identity()
    assert registry.register_tree("task-a", WINDOW, [twin, twin]) == {}
    issued = registry.register_tree("task-a", WINDOW, [twin])
    assert issued == {make_ref(twin): "Save"}
    assert registry.lookup("task-a", make_ref(twin)).identity == twin


def test_register_tree_skips_ambiguous_elements():
    registry = RefRegistry()
    identities = [_identity("Save"), _identity("Cancel", automation_id="cancel"), _identity("Save")]
    issued = registry.register_tree("task-a", WINDOW, identities)
    assert len(issued) == 1
    assert list(issued.values()) == ["Cancel"]


def test_an_empty_task_id_is_refused():
    with pytest.raises(StaleRef):
        RefRegistry().register("   ", _identity())


def test_forget_clears_one_task_and_leaves_the_others():
    registry = RefRegistry()
    a = registry.register("task-a", _identity())
    registry.register("task-b", _identity(name="Cancel", automation_id="cancel"))
    registry.forget("task-a")
    assert registry.tasks() == ("task-b",)
    with pytest.raises(StaleRef):
        registry.lookup("task-a", a)


# -- verification ---------------------------------------------------------

def test_an_unchanged_element_verifies():
    registry = RefRegistry()
    identity = _identity()
    ref = registry.register("task-a", identity)
    assert registry.verify("task-a", ref, identity) == identity


def test_a_changed_element_fails_verification_and_names_the_field():
    registry = RefRegistry()
    ref = registry.register("task-a", _identity())
    with pytest.raises(StaleRef) as excinfo:
        registry.verify("task-a", ref, _identity("Save as"))
    assert excinfo.value.detail["changed"] == ["name"]


def test_a_moved_element_fails_verification():
    registry = RefRegistry()
    ref = registry.register("task-a", _identity())
    with pytest.raises(StaleRef) as excinfo:
        registry.verify("task-a", ref, _identity(rect=Rect(9, 9, 9, 9)))
    assert "rect" in excinfo.value.detail["changed"]


# -- the acceptance property ---------------------------------------------

def test_an_action_cannot_land_on_an_element_that_changed_after_the_read():
    """Read, mutate the desktop, then try to act: the act is refused."""
    original = _identity("Save")
    backend = StubBackend([original])
    registry = RefRegistry()
    ref = registry.register("task-a", original, WINDOW)
    assert ref is not None

    # The desktop moves on: the button is renamed, so the same reference now
    # names something that is not what was read.
    backend.identities = [_identity("Save as")]

    with pytest.raises(StaleRef):
        registry.resolve_with(backend, "task-a", ref)


def test_the_action_path_resolves_through_the_provider_when_nothing_changed():
    original = _identity("Save")
    backend = StubBackend([original])
    registry = RefRegistry()
    ref = registry.register("task-a", original, WINDOW)
    assert registry.resolve_with(backend, "task-a", ref) == original
    assert backend.resolve_calls == [original], "the action path must re-read, not trust the cache"


def test_a_reference_is_refused_before_the_provider_is_even_asked_in_another_task():
    backend = StubBackend([_identity()])
    registry = RefRegistry()
    ref = registry.register("task-a", _identity())
    with pytest.raises(StaleRef):
        registry.resolve_with(backend, "task-b", ref)
    assert backend.resolve_calls == [], "a foreign reference must not reach the provider"
