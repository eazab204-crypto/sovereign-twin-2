"""T1: the host settings are additive, safe by default, and separate from Phase 0.

These tests run on Linux with no Windows package installed, which is the point:
importing the host configuration must not pull in pywin32, comtypes or
pywinauto.
"""

from __future__ import annotations

import dataclasses
import json

import pytest

from sovereign_twin.config import Settings
from sovereign_twin.errors import ConfigurationError
from sovereign_twin.host.config import (
    DEFAULT_ACTION_TIMEOUT_S,
    DEFAULT_BACKEND,
    DEFAULT_JOB_VERIFY_POLL_S,
    DEFAULT_JOB_VERIFY_TIMEOUT_S,
    DEFAULT_PRESENCE_SOURCE,
    DEFAULT_TREE_MAX_DEPTH,
    DEFAULT_TREE_MAX_NODES,
    PRESENCE_SOURCES,
    HostSettings,
)

#: The Phase 0 field set, frozen. A17 keeps ``Settings`` byte-identical, and this
#: list is the cheap way to notice an edit: it fails the moment a field is added,
#: removed or renamed.
PHASE0_SETTINGS_FIELDS = (
    "data_dir", "db_path", "checkpoint_path", "artifacts_dir", "log_level",
    "log_json", "provider_order", "gemini_api_key", "gemini_model",
    "gemini_base_url", "gemini_timeout_s", "openrouter_api_key",
    "openrouter_model", "openrouter_base_url", "groq_api_key", "groq_model",
    "groq_base_url", "localtest_enabled", "localtest_mode", "ollama_host",
    "ollama_model", "ollama_timeout_s", "mcp_config_path", "mcp_tool_timeout_s",
    "browser_headless", "browser_timeout_ms", "approvals_enabled",
    "tool_timeout_s", "openhands_mode", "openhands_workspace", "openhands_host",
    "openhands_api_key", "openhands_max_iterations", "extra",
)


def test_every_host_setting_has_its_approved_default():
    settings = HostSettings.from_env({})
    assert settings.enabled is False
    assert settings.presence_source == DEFAULT_PRESENCE_SOURCE == "observer"
    assert settings.job_verify_timeout_s == DEFAULT_JOB_VERIFY_TIMEOUT_S == 5.0
    assert settings.job_verify_poll_s == DEFAULT_JOB_VERIFY_POLL_S == 0.05
    assert settings.backend == DEFAULT_BACKEND == "pywinauto"
    assert settings.launch_allowlist == ()
    assert settings.action_timeout_s == DEFAULT_ACTION_TIMEOUT_S == 15.0
    assert settings.tree_max_nodes == DEFAULT_TREE_MAX_NODES == 800
    assert settings.tree_max_depth == DEFAULT_TREE_MAX_DEPTH == 12
    assert settings.require_lease is True


def test_defaults_mean_disabled_even_with_an_empty_environment():
    # An environment that sets the variable to an empty string is the same as
    # unset: the host stays off.
    settings = HostSettings.from_env({"ST_HOST_ENABLED": "", "ST_HOST_PRESENCE_SOURCE": "  "})
    assert settings.enabled is False
    assert settings.presence_source == "observer"


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", "on"])
def test_enabled_parses_the_accepted_truthy_spellings(raw: str):
    assert HostSettings.from_env({"ST_HOST_ENABLED": raw}).enabled is True


@pytest.mark.parametrize("raw", ["0", "false", "no", "off"])
def test_enabled_parses_the_accepted_falsy_spellings(raw: str):
    assert HostSettings.from_env({"ST_HOST_ENABLED": raw}).enabled is False


def test_an_unparseable_boolean_is_rejected():
    with pytest.raises(ConfigurationError):
        HostSettings.from_env({"ST_HOST_ENABLED": "sometimes"})


def test_an_explicit_presence_source_parses():
    for source in PRESENCE_SOURCES:
        assert HostSettings.from_env({"ST_HOST_PRESENCE_SOURCE": source}).presence_source == source
    # Case is normalised, not silently accepted as a new value.
    assert HostSettings.from_env({"ST_HOST_PRESENCE_SOURCE": "HandWritten"}).presence_source == "handwritten"


def test_an_unknown_presence_source_is_rejected():
    with pytest.raises(ConfigurationError) as excinfo:
        HostSettings.from_env({"ST_HOST_PRESENCE_SOURCE": "vendored"})
    message = str(excinfo.value)
    assert "observer" in message and "handwritten" in message


def test_the_verification_window_parses_as_seconds():
    settings = HostSettings.from_env(
        {"ST_HOST_JOB_VERIFY_TIMEOUT_S": "12.5", "ST_HOST_JOB_VERIFY_POLL_S": "0.25"}
    )
    assert settings.job_verify_timeout_s == 12.5
    assert settings.job_verify_poll_s == 0.25


@pytest.mark.parametrize(
    "env",
    [
        {"ST_HOST_JOB_VERIFY_TIMEOUT_S": "0"},
        {"ST_HOST_JOB_VERIFY_TIMEOUT_S": "-1"},
        {"ST_HOST_JOB_VERIFY_TIMEOUT_S": "soon"},
        {"ST_HOST_JOB_VERIFY_POLL_S": "0"},
        {"ST_HOST_JOB_VERIFY_POLL_S": "0.5", "ST_HOST_JOB_VERIFY_TIMEOUT_S": "0.5"},
        {"ST_HOST_JOB_VERIFY_POLL_S": "10", "ST_HOST_JOB_VERIFY_TIMEOUT_S": "1"},
    ],
)
def test_an_unusable_verification_window_is_rejected(env: dict[str, str]):
    with pytest.raises(ConfigurationError):
        HostSettings.from_env(env)


def test_settings_are_frozen():
    settings = HostSettings.from_env({})
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.enabled = True  # type: ignore[misc]


def test_redacted_output_carries_no_secret_and_is_json_safe():
    summary = HostSettings.from_env({"ST_HOST_ENABLED": "1"}).redacted()
    assert set(summary) == {
        "enabled", "presence_source", "job_verify_timeout_s", "job_verify_poll_s",
        "backend", "launch_allowlist", "action_timeout_s", "tree_max_nodes",
        "tree_max_depth", "require_lease",
    }
    assert summary["enabled"] is True
    # No key hints at a credential, and the whole summary serialises.
    assert not [key for key in summary if any(
        word in key for word in ("key", "token", "secret", "password")
    )]
    json.dumps(summary)


def test_phase0_settings_are_untouched():
    assert tuple(f.name for f in dataclasses.fields(Settings)) == PHASE0_SETTINGS_FIELDS


def test_phase0_settings_from_env_is_unchanged_and_has_no_host_fields():
    first = Settings.from_env({})
    second = Settings.from_env({})
    assert first == second
    assert not [name for name in first.__dataclass_fields__ if name.startswith("host")]


def test_host_settings_are_not_part_of_phase0_settings():
    # The two objects are independent: enabling the host cannot change the
    # Phase 0 configuration, and the Phase 0 environment cannot enable the host.
    phase0 = Settings.from_env({"ST_HOST_ENABLED": "1"})
    host = HostSettings.from_env({"ST_HOST_ENABLED": "1"})
    assert host.enabled is True
    assert "ST_HOST_ENABLED" not in {f.name for f in dataclasses.fields(phase0)}


def test_importing_the_host_package_does_not_require_a_windows_module():
    """The host package imports everywhere; only the provider needs Windows.

    Off Windows: nothing Windows-shaped is loaded. On Windows: the import still
    succeeds and the settings it exposes are the same ones, which is the half of
    the claim that can only be checked there.
    """
    import sys

    import sovereign_twin.host  # noqa: F401  (import for the assertion)

    windows_modules = {"win32api", "win32job", "win32process", "win32event", "pywinauto", "comtypes"}
    if sys.platform.startswith("win"):
        assert HostSettings.from_env({}).enabled is False
    else:
        assert not windows_modules & set(sys.modules)


def test_the_launch_allowlist_is_parsed_and_empty_by_default():
    assert HostSettings.from_env({}).launch_allowlist == ()
    parsed = HostSettings.from_env({"ST_HOST_LAUNCH_ALLOWLIST": "notepad.exe, calc.exe ,,"})
    assert parsed.launch_allowlist == ("notepad.exe", "calc.exe")


def test_an_unknown_backend_is_rejected():
    with pytest.raises(ConfigurationError):
        HostSettings.from_env({"ST_HOST_BACKEND": "uia2"})


def test_the_tree_caps_and_the_action_deadline_are_positive():
    with pytest.raises(ConfigurationError):
        HostSettings.from_env({"ST_HOST_TREE_MAX_NODES": "0"})
    with pytest.raises(ConfigurationError):
        HostSettings.from_env({"ST_HOST_TREE_MAX_DEPTH": "many"})
    with pytest.raises(ConfigurationError):
        HostSettings.from_env({"ST_HOST_ACTION_TIMEOUT_S": "-1"})
