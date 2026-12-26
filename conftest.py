"""Root pytest configuration.

This file is additive: it exists so the host's native suite can be switched on
with a command-line flag instead of an environment variable, and it changes
nothing about how any existing test is collected or run.

The environment variables still work exactly as they did. The flags are a second
way in, for a machine where an environment variable name does not survive being
typed.
"""

from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("host")
    group.addoption(
        "--run-native", action="store_true", default=False,
        help="run the Windows host native suite (same as ST_HOST_NATIVE=1)",
    )
    group.addoption(
        "--run-native-manual", action="store_true", default=False,
        help="include the native scenarios that need a person at the keyboard "
             "(same as ST_NATIVE_MANUAL=1)",
    )


def pytest_configure(config: pytest.Config) -> None:
    from sovereign_twin.host import native_gate

    native_gate.set_options(
        native=bool(config.getoption("run_native", default=False)),
        manual=bool(config.getoption("run_native_manual", default=False)),
    )
