"""The closed exempt set (T5, I13).

Exactly two of the five host tools may run without a live availability grant,
because they are reads: they observe the desktop and change nothing. The set is
closed and written down here rather than inferred at call time, so a new tool
cannot become exempt by accident, and a name that is not in the list is treated
as gated.

T6 registers the five tools against this classification; nothing here depends on
T6, which is why the rule can be tested now.
"""

from __future__ import annotations

#: The only tools that may run without a grant: the two reads.
EXEMPT_TOOLS: frozenset[str] = frozenset({
    "host.windows_list_windows",
    "host.windows_read_tree",
})

#: The six tools the host registers, for completeness of the closed set. The
#: process tool is gated like every other write: the exemption below is still
#: exactly the two reads.
HOST_TOOLS: frozenset[str] = EXEMPT_TOOLS | {
    "host.windows_act",
    "host.windows_launch",
    "host.windows_screenshot",
    "host.windows_process",
}

EXEMPT = "exempt"
GATED = "gated"


def is_exempt(tool_name: str) -> bool:
    """Whether a tool may run without a live grant. Unknown names are gated."""
    return tool_name in EXEMPT_TOOLS


def classify(tool_name: str) -> str:
    return EXEMPT if is_exempt(tool_name) else GATED
