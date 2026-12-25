"""Error taxonomy.

Every failure the kernel can raise is one of these, so callers never have to
guess whether an exception means "denied", "unavailable" or "unknown outcome".
"""

from __future__ import annotations


class SovereignError(Exception):
    """Base class for every error the kernel raises deliberately."""


class ConfigurationError(SovereignError):
    """The environment or a config file cannot be used as given."""


class PolicyDenied(SovereignError):
    """Policy refused the action. Nothing ran."""

    def __init__(self, reason: str, *, tool: str | None = None, detail: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.tool = tool
        self.detail = detail or {}


class ValidationFailed(PolicyDenied):
    """Arguments did not validate against the tool's declared schema."""


class ApprovalRequired(SovereignError):
    """The action needs an owner decision before it may run."""

    def __init__(self, approval_id: str, action_digest: str, summary: str):
        super().__init__(f"approval required: {summary}")
        self.approval_id = approval_id
        self.action_digest = action_digest
        self.summary = summary


class ApprovalInvalid(SovereignError):
    """An approval exists but does not cover this action."""


class ProviderUnavailable(SovereignError):
    """A model provider could not be reached or has no usable model."""


class QuotaExhausted(ProviderUnavailable):
    """The provider answered with a quota or rate-limit error."""


class ProviderResponseInvalid(SovereignError):
    """A provider answered, but not in the shape the contract requires."""


class MCPUnavailable(SovereignError):
    """An MCP server could not be started, reached or kept alive."""


class MCPToolFailed(SovereignError):
    """An MCP tool ran and reported an error."""


class BrowserUnavailable(SovereignError):
    """Playwright could not start a browser."""


class AdapterUnavailable(SovereignError):
    """An optional execution backend is not installed or cannot run here."""


class OperationUncertain(SovereignError):
    """An operation was attempted and its outcome is unknown.

    Raised instead of repeating an irreversible action. Recovery reconciles it.
    """


class IntegrityError_(SovereignError):
    """The event ledger or a receipt failed verification."""
