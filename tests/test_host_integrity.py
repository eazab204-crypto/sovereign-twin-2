"""The host's own integrity level, and what a run collected from it can claim.

The design forbids an elevated host. That is not a preference: an elevated host
has no target above it, so the refusal this project calls a boundary cannot be
exercised from one, and a green native run collected there proves less than it
looks like it proves.
"""

from __future__ import annotations

from sovereign_twin.host import integrity


def test_an_elevated_host_produces_a_warning_that_names_the_consequence():
    warning = integrity.posture_warning("high")
    assert warning is not None
    assert "elevated" in warning
    assert "integrity boundary" in warning
    assert "owner-machine" in warning


def test_a_system_level_host_is_treated_as_elevated():
    assert integrity.posture_warning("system") is not None


def test_an_ordinary_host_says_nothing():
    assert integrity.posture_warning("medium") is None


def test_an_unreadable_level_is_not_called_elevated():
    # Unknown is not evidence of elevation, so nothing is asserted about it.
    assert integrity.posture_warning("unknown") is None
    assert integrity.is_elevated("unknown") is False


def test_the_boundary_is_crossed_only_towards_an_elevated_target():
    assert integrity.target_is_above_us("high", "medium") is True
    assert integrity.target_is_above_us("high", "high") is False
    assert integrity.target_is_above_us("medium", "medium") is False
