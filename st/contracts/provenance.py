"""Provenance and trust metadata.

Every piece of content that can influence a decision carries where it came
from. The kernel does not ask a model whether content is trustworthy; the
origin decides, and the decision is recorded.
"""

from __future__ import annotations

from pydantic import Field

from .base import ContractModel
from .enums import ProvenanceKind, TrustLevel

#: Default trust per origin. Tool output is the one entry that is refined at
#: runtime: a native tool's output is semi-trusted, an MCP server's is not.
DEFAULT_TRUST: dict[ProvenanceKind, TrustLevel] = {
    ProvenanceKind.OWNER_INSTRUCTION: TrustLevel.TRUSTED,
    ProvenanceKind.SYSTEM_POLICY: TrustLevel.TRUSTED,
    ProvenanceKind.AGENT_OUTPUT: TrustLevel.SEMI_TRUSTED,
    ProvenanceKind.MODEL_SUMMARY: TrustLevel.SEMI_TRUSTED,
    ProvenanceKind.TOOL_OUTPUT: TrustLevel.SEMI_TRUSTED,
    ProvenanceKind.BROWSER_CONTENT: TrustLevel.UNTRUSTED,
    ProvenanceKind.FILE_DOCUMENT: TrustLevel.UNTRUSTED,
    ProvenanceKind.MCP_RESPONSE: TrustLevel.UNTRUSTED,
    ProvenanceKind.EXTERNAL_AGENT_OUTPUT: TrustLevel.UNTRUSTED,
}


class Provenance(ContractModel):
    """One labelled piece of content and the trust its origin implies."""

    kind: ProvenanceKind
    trust: TrustLevel | None = None
    source_ref: str | None = Field(
        default=None,
        max_length=512,
        description="Where it came from: URL, path, server id or message id.",
    )

    def effective_trust(self) -> TrustLevel:
        return self.trust or DEFAULT_TRUST[self.kind]

    def is_untrusted(self) -> bool:
        return self.effective_trust() is TrustLevel.UNTRUSTED
