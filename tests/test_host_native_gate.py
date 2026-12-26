"""The two ways into the native suite agree.

A flag and an environment variable are two spellings of one decision. If they
ever disagree, one of them is lying about whether the suite ran, and the quieter
one wins by accident.
"""

from __future__ import annotations

import pytest

from sovereign_twin.host import native_gate


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv(native_gate.NATIVE_ENV, raising=False)
    monkeypatch.delenv(native_gate.MANUAL_ENV, raising=False)
    native_gate.set_options()
    yield
    native_gate.set_options()


def test_nothing_switched_on_means_no_native_run():
    assert native_gate.native_enabled() is False
    assert native_gate.manual_enabled() is False


def test_the_environment_variable_switches_it_on(monkeypatch):
    monkeypatch.setenv(native_gate.NATIVE_ENV, "1")
    assert native_gate.native_enabled() is True
    assert native_gate.manual_enabled() is False


def test_the_flag_switches_it_on():
    native_gate.set_options(native=True)
    assert native_gate.native_enabled() is True
    assert native_gate.manual_enabled() is False


def test_the_two_paths_agree(monkeypatch):
    native_gate.set_options(native=True)
    by_flag = native_gate.native_enabled()
    native_gate.set_options(native=False)
    monkeypatch.setenv(native_gate.NATIVE_ENV, "1")
    by_variable = native_gate.native_enabled()
    assert by_flag is by_variable is True


def test_the_manual_flag_and_variable_agree(monkeypatch):
    native_gate.set_options(native=True, manual=True)
    by_flag = native_gate.manual_enabled()
    native_gate.set_options(native=True)
    monkeypatch.setenv(native_gate.MANUAL_ENV, "1")
    by_variable = native_gate.manual_enabled()
    assert by_flag is by_variable is True


def test_a_value_other_than_one_is_not_switched_on(monkeypatch):
    monkeypatch.setenv(native_gate.NATIVE_ENV, "true")
    assert native_gate.native_enabled() is False


def test_the_reasons_name_both_ways_in():
    assert "--run-native" in native_gate.reason()
    assert native_gate.NATIVE_ENV in native_gate.reason()
    assert "--run-native-manual" in native_gate.manual_reason()


def test_the_options_are_registered(pytestconfig):
    assert pytestconfig.getoption("run_native") in (True, False)
    assert pytestconfig.getoption("run_native_manual") in (True, False)
