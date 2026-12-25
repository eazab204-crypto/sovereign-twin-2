"""Shared fixtures.

Every test gets its own data directory, database and checkpoint file, so tests
never share state and a failure cannot leak into the next test.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sovereign_twin.app import build_runtime
from sovereign_twin.config import Settings
from sovereign_twin.providers.base import ChatResponse, ModelProvider, ProviderHealth


def make_settings(root: Path, **overrides) -> Settings:
    env = {
        "ST_DATA_DIR": str(root / "data"),
        "ST_DB_PATH": str(root / "data" / "test.db"),
        "ST_CHECKPOINT_PATH": str(root / "data" / "checkpoints.db"),
        "ST_ARTIFACTS_DIR": str(root / "artifacts"),
        "ST_OPENHANDS_WORKSPACE": str(root / "data" / "software"),
        "ST_PROVIDER_ORDER": "ollama",
        "ST_LOG_LEVEL": "CRITICAL",
        "ST_LOG_FORMAT": "json",
    }
    env.update({k: str(v) for k, v in overrides.items()})
    return Settings.from_env(env, root=root)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def runtime(settings):
    rt = build_runtime(settings, start_mcp=False)
    try:
        yield rt
    finally:
        rt.close()


@pytest.fixture
def project(runtime):
    return runtime.tasks.create_project("test-project")


class ScriptedProvider(ModelProvider):
    """A provider that returns fixed text.

    Used only where the *provider* is not the thing under test - the workflow,
    for example. Anything about a real provider is tested against the real
    provider or with a mocked HTTP transport.
    """

    name = "scripted"
    kind = "cloud"

    def __init__(self, text: str = "", *, available: bool = True):
        self.text = text
        self.available = available
        self.calls = 0

    def health(self) -> ProviderHealth:
        return ProviderHealth(self.available, "scripted provider", models=["scripted-1"])

    def complete(self, request) -> ChatResponse:
        self.calls += 1
        return ChatResponse(text=self.text, provider=self.name, model="scripted-1")

    def stream(self, request):
        yield self.text


@pytest.fixture
def scripted_gateway(runtime):
    from sovereign_twin.providers.gateway import ModelGateway

    plan = {"steps": [
        {"tool": "artifact.write_text", "arguments": {"name": "plan.txt", "text": "planned"},
         "why": "record the plan"},
    ]}
    provider = ScriptedProvider(json.dumps(plan))
    gateway = ModelGateway({"scripted": provider}, ("scripted",))
    runtime.nodes.gateway = gateway
    return gateway
