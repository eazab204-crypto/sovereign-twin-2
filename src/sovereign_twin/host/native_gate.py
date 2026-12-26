"""Whether the native suite may run, decided in one place (T9).

There are two ways in, and they mean exactly the same thing:

* the environment variables ``ST_HOST_NATIVE`` and ``ST_NATIVE_MANUAL``, which is
  what CI uses and what the documented run sheet used to say;
* the pytest options ``--run-native`` and ``--run-native-manual``, which exist
  because an environment variable name does not always survive the trip from a
  chat window to a terminal, and a name that arrives mangled looks like a test
  that silently did nothing.

A flag is not a weaker gate: ``native_enabled()`` returns the same answer whether
it was switched on by the variable or by the option. The tests in
``tests/test_host_native_gate.py`` hold the two paths to each other.
"""

from __future__ import annotations

import os

NATIVE_ENV = "ST_HOST_NATIVE"
MANUAL_ENV = "ST_NATIVE_MANUAL"

#: Set once, during pytest_configure, from the parsed options.
_options: dict[str, bool] = {"native": False, "manual": False}


def set_options(*, native: bool = False, manual: bool = False) -> None:
    _options["native"] = bool(native)
    _options["manual"] = bool(manual)


def options() -> dict[str, bool]:
    return dict(_options)


def _env(name: str) -> bool:
    return os.environ.get(name) == "1"


def native_enabled() -> bool:
    """May the native suite run at all?"""
    return _options["native"] or _env(NATIVE_ENV)


def manual_enabled() -> bool:
    """May the scenarios that need a person at the keyboard run?"""
    return _options["manual"] or _env(MANUAL_ENV)


def reason() -> str:
    return (f"the native suite runs only when asked: pass --run-native "
            f"or set {NATIVE_ENV}=1")


def manual_reason() -> str:
    return (f"this scenario needs the owner at the keyboard: pass "
            f"--run-native-manual or set {MANUAL_ENV}=1")
