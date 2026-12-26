"""Windows Host Agent (Phase 1).

Everything under this package is additive: no module here is imported by the
Phase 0 kernel, and importing the package pulls in no Windows-only dependency.
The host is reachable only through ``python -m sovereign_twin.host``, which is
off unless ``ST_HOST_ENABLED`` is set.
"""

from __future__ import annotations

__all__: list[str] = []
