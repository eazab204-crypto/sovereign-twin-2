"""Software-engineering backend: OpenHands SDK behind a narrow adapter."""

from .openhands_backend import OpenHandsBackend, probe_environment

__all__ = ["OpenHandsBackend", "probe_environment"]
