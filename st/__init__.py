"""Sovereign Twin 2.0 kernel.

Phase 0 scope: core contracts, the immutable event ledger, SQLite persistence,
idempotent execution, and the security foundation. Nothing in this package
imports a model provider, a workflow engine, a browser or an MCP client.
"""

__version__ = "0.1.0"

#: Contract schema version implemented by this package.
CONTRACT_SCHEMA_VERSION = 1
