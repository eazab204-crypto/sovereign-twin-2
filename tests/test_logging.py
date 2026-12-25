from __future__ import annotations

from sovereign_twin.logging import redaction_processor


def test_secrets_are_redacted_in_log_events():
    event = {
        "event": "call",
        "api_key": "AIza" + "x" * 30,
        "nested": {"authorization": "Bearer abc", "note": "AQ.Ab8RN6L" + "y" * 20},
        "text": "the key is sk-" + "z" * 20,
    }
    clean = redaction_processor(None, "test", event)
    assert clean["api_key"] == "[REDACTED]"
    assert clean["nested"]["authorization"] == "[REDACTED]"
    assert "[REDACTED]" in clean["nested"]["note"]
    assert "[REDACTED]" in clean["text"]
    assert clean["event"] == "call"
