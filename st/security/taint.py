"""Taint tracking for content that came from outside.

The rule the architecture commits to: any tool that reads untrusted content
cannot, in the same task, call a tool that spends money, sends a message or
exports data without an approval. That is enforced by carrying provenance on the
task and consulting it in policy, not by inspecting text for instructions.

This is the foundation, not the whole of taint tracking. Sensitive-data flow
(credentials, personal data) is tagged in the same structure but the propagation
rules across artifacts are Phase 1 work.
"""

from __future__ import annotations

from pydantic import Field

from ..contracts.base import ContractModel
from ..contracts.enums import ProvenanceKind, TrustLevel
from ..contracts.provenance import DEFAULT_TRUST, Provenance


class TaintSet(ContractModel):
    """The provenance accumulated by one task, deduplicated and immutable."""

    sources: tuple[Provenance, ...] = Field(default_factory=tuple)

    @classmethod
    def empty(cls) -> "TaintSet":
        return cls()

    @classmethod
    def of(cls, *provenance: Provenance) -> "TaintSet":
        result = cls.empty()
        for item in provenance:
            result = result.add(item)
        return result

    def add(self, provenance: Provenance) -> "TaintSet":
        for existing in self.sources:
            if existing == provenance:
                return self
        return TaintSet(sources=(*self.sources, provenance))

    def merge(self, other: "TaintSet") -> "TaintSet":
        result = self
        for item in other.sources:
            result = result.add(item)
        return result

    def mark(
        self,
        kind: ProvenanceKind,
        source_ref: str | None = None,
        trust: TrustLevel | None = None,
    ) -> "TaintSet":
        return self.add(Provenance(kind=kind, source_ref=source_ref, trust=trust))

    @property
    def untrusted(self) -> bool:
        return any(item.is_untrusted() for item in self.sources)

    def untrusted_kinds(self) -> tuple[ProvenanceKind, ...]:
        return tuple(sorted({item.kind for item in self.sources if item.is_untrusted()}, key=str))

    def kinds(self) -> tuple[ProvenanceKind, ...]:
        return tuple(sorted({item.kind for item in self.sources}, key=str))

    def describe(self) -> tuple[str, ...]:
        return tuple(
            f"{item.kind.value}:{item.effective_trust().value}"
            + (f"@{item.source_ref}" if item.source_ref else "")
            for item in self.sources
        )


def from_owner(source_ref: str | None = None) -> Provenance:
    return Provenance(kind=ProvenanceKind.OWNER_INSTRUCTION, source_ref=source_ref)


def from_policy(source_ref: str | None = None) -> Provenance:
    return Provenance(kind=ProvenanceKind.SYSTEM_POLICY, source_ref=source_ref)


def from_untrusted(kind: ProvenanceKind, source_ref: str | None = None) -> Provenance:
    return Provenance(kind=kind, trust=DEFAULT_TRUST[kind], source_ref=source_ref)
