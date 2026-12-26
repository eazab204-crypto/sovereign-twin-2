"""Element references and staleness (T4).

A reference is what the model sees: an opaque ``r`` plus a short hash. It is not
a pointer, a handle or a runtime id, and it cannot be forged into one. What it
does is name one element that was read at a moment, inside one task, so that an
action can be refused when the desktop has moved on.

The rule this module exists to enforce, in the plan's words: **an action can
never be sent to an element that is not the one that was read.**
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

from .errors import StaleRef
from .windows_backend import ElementIdentity, Rect, WindowInfo

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .windows_backend import WindowsBackend

#: Marks "no entry" in a table whose values are identities or None.
_MISSING = object()

#: A reference is this prefix plus REF_HEX_LENGTH hexadecimal characters.
REF_PREFIX = "r"
REF_HEX_LENGTH = 16

#: The identity fields a reference is built from, in a fixed order. Adding a
#: field here changes every reference, which is why it is a deliberate act.
REF_FIELDS = ("window_handle", "runtime_id", "control_type", "automation_id",
              "name", "class_name", "rect")


def _rect_key(rect: Rect) -> str:
    return ",".join(str(part) for part in rect.as_tuple())


def ref_material(identity: ElementIdentity) -> str:
    """The exact string a reference hashes. Stable across runs and platforms."""
    runtime = "" if identity.runtime_id is None else "|".join(identity.runtime_id)
    return "\x1f".join((
        str(identity.window_handle),
        runtime,
        identity.control_type,
        identity.automation_id,
        identity.name,
        identity.class_name,
        _rect_key(identity.rect),
    ))


def ref_hash(identity: ElementIdentity) -> str:
    """The short hash inside a reference."""
    digest = hashlib.sha256(ref_material(identity).encode("utf-8")).hexdigest()
    return digest[:REF_HEX_LENGTH]


def make_ref(identity: ElementIdentity) -> str:
    return REF_PREFIX + ref_hash(identity)


def is_ref(value: object) -> bool:
    """Whether a value has the shape of a reference, without trusting its content."""
    if not isinstance(value, str) or not value.startswith(REF_PREFIX):
        return False
    body = value[len(REF_PREFIX):]
    return len(body) == REF_HEX_LENGTH and all(ch in "0123456789abcdef" for ch in body)


@dataclass(frozen=True)
class RefEntry:
    """One issued reference: the ref, the task it belongs to, and what it named."""

    ref: str
    task_id: str
    identity: ElementIdentity
    window: WindowInfo | None = None


class RefRegistry:
    """Per-task references, and the only place that knows what they point at.

    Deliberately in memory. A reference that survives a restart would be a
    pointer to a desktop that no longer exists, so nothing here is persisted.
    """

    def __init__(self) -> None:
        self._by_task: dict[str, dict[str, ElementIdentity | None]] = {}
        self._windows: dict[str, dict[str, WindowInfo]] = {}

    # -- issuing ----------------------------------------------------------

    def register(self, task_id: str, identity: ElementIdentity,
                 window: WindowInfo | None = None) -> str | None:
        """Issue a reference for one element, or None when it cannot be issued.

        Registering the same element again is not a collision: it hashes to the
        same reference because it is the same element, and the reference it
        already has is the right answer. Only ``register_tree`` sees a whole read
        and can therefore tell "this element was read twice" from "these are two
        elements", which is where ambiguity is decided.

        None here means the slot is already unusable for this task: either an
        earlier read could not tell two elements apart, or a different element
        hashed to the same reference.
        """
        self._require_task(task_id)
        table = self._by_task.setdefault(task_id, {})
        ref = make_ref(identity)
        existing = table.get(ref, _MISSING)
        if existing is not _MISSING:
            if existing is None or existing != identity:
                return None
            if window is not None:
                self._windows.setdefault(task_id, {})[ref] = window
            return ref
        table[ref] = identity
        if window is not None:
            self._windows.setdefault(task_id, {})[ref] = window
        return ref

    def register_tree(self, task_id: str, window: WindowInfo,
                      identities: Iterable[ElementIdentity]) -> dict[str, str]:
        """Issue references for one whole read of one window.

        Ambiguity is a property of a read, not of a task. Two elements in this
        read that cannot be told apart get no reference, because choosing between
        them would be guessing. The same element read again keeps the reference it
        already had, and a slot that an earlier read had to refuse is restored
        once a read sees exactly one element with that identity again.

        The tenth native run failed here: every second read of the same window
        poisoned its own references, so no action could follow a read.
        """
        self._require_task(task_id)
        identities = list(identities)
        counts = Counter(make_ref(identity) for identity in identities)
        table = self._by_task.setdefault(task_id, {})
        windows = self._windows.setdefault(task_id, {})
        issued: dict[str, str] = {}
        for identity in identities:
            ref = make_ref(identity)
            if counts[ref] > 1:
                table[ref] = None                # indistinguishable in this read
                continue
            existing = table.get(ref, _MISSING)
            if existing is not _MISSING and existing is not None and existing != identity:
                table[ref] = None                # a different element, same reference
                continue
            table[ref] = identity                # issued, refreshed, or restored
            windows[ref] = window
            issued[ref] = identity.name or identity.control_type or identity.automation_id
        return issued

    def refusal_reason(self, task_id: str, identity: ElementIdentity) -> str:
        """Why this identity has no reference, in words a failure message can carry."""
        table = self._by_task.get(task_id, {})
        ref = make_ref(identity)
        if ref not in table:
            return "not registered: no read of this element has happened for this task"
        if table[ref] is None:
            return ("ambiguous: two elements in the same read were indistinguishable, "
                    "or a different element hashed to the same reference")
        return "no reference was issued for this read"

    # -- using ------------------------------------------------------------

    def lookup(self, task_id: str, ref: str) -> RefEntry:
        """The entry a reference names, or a refusal."""
        self._require_task(task_id)
        if not is_ref(ref):
            raise StaleRef("not a reference: wrong shape", ref=ref, task=task_id)
        table = self._by_task.get(task_id, {})
        if ref not in table:
            raise StaleRef(
                "unknown reference for this task: it was never issued here, or it "
                "belongs to another task",
                ref=ref, task=task_id,
            )
        identity = table[ref]
        if identity is None:
            raise StaleRef(
                "ambiguous reference: more than one element matched when it was read",
                ref=ref, task=task_id,
            )
        return RefEntry(ref=ref, task_id=task_id, identity=identity,
                        window=self._windows.get(task_id, {}).get(ref))

    def verify(self, task_id: str, ref: str, current: ElementIdentity) -> ElementIdentity:
        """Compare what the reference named with what is there now."""
        entry = self.lookup(task_id, ref)
        changed = [name for name in REF_FIELDS
                   if getattr(entry.identity, name) != getattr(current, name)]
        if changed:
            raise StaleRef(
                "the element changed since it was read: " + ", ".join(changed),
                ref=ref, task=task_id, changed=changed,
            )
        return current

    def resolve_with(self, backend: "WindowsBackend", task_id: str, ref: str) -> ElementIdentity:
        """Re-read through the provider, then verify. The action path uses this."""
        entry = self.lookup(task_id, ref)
        current = backend.resolve(entry.identity.window_handle, entry.identity)
        return self.verify(task_id, ref, current)

    # -- lifecycle --------------------------------------------------------

    def forget(self, task_id: str) -> None:
        self._by_task.pop(task_id, None)
        self._windows.pop(task_id, None)

    def tasks(self) -> tuple[str, ...]:
        return tuple(sorted(self._by_task))

    def __len__(self) -> int:
        return sum(len(table) for table in self._by_task.values())

    @staticmethod
    def _require_task(task_id: str) -> None:
        if not task_id or not str(task_id).strip():
            raise StaleRef("a reference belongs to a task; none was given")
