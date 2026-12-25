"""MCP gateway tests against the real official SDK and a real stdio server."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from sovereign_twin.errors import PolicyDenied
from sovereign_twin.mcp_gateway.config import MCPServerConfig, MCPToolPolicy, load_configs
from sovereign_twin.mcp_gateway.gateway import MCPGateway


@pytest.fixture
def mcp_config(tmp_path) -> Path:
    notes = tmp_path / "notes"
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"servers": [{
        "name": "workspace",
        "transport": "stdio",
        "command": "{python}",
        "args": ["-m", "sovereign_twin.mcp_gateway.servers.workspace_tools", "--notes-dir", str(notes)],
        "allowed_tools": ["write_note", "read_note", "list_notes"],
        "tools": {"write_note": {"risk": "medium", "side_effect": "write", "requires_approval": False}},
    }]}), encoding="utf-8")
    return path


@pytest.mark.integration
def test_gateway_discovers_and_invokes(mcp_config):
    configs = load_configs(mcp_config)
    with MCPGateway(configs, tool_timeout_s=20) as gateway:
        servers = gateway.servers()
        assert servers[0]["status"] == "ready"
        names = {tool["name"] for tool in gateway.tools()}
        assert {"write_note", "read_note", "list_notes"} <= names
        assert "sha256_file" not in names  # not in allowed_tools, so not exposed

        written = gateway.call("workspace", "write_note", {"name": "a.txt", "content": "hello"})
        assert written["is_error"] is False
        assert written["data"]["bytes"] == 5
        read_back = gateway.call("workspace", "read_note", {"name": "a.txt"})
        assert read_back["data"]["content"] == "hello"
        assert gateway.health()["workspace"]["ok"] is True


@pytest.mark.integration
def test_gateway_rejects_unregistered_server_and_invalid_arguments(mcp_config):
    with MCPGateway(load_configs(mcp_config), tool_timeout_s=20) as gateway:
        with pytest.raises(PolicyDenied):
            gateway.call("not-registered", "write_note", {"name": "a.txt", "content": "x"})
        with pytest.raises(PolicyDenied):
            gateway.call("workspace", "write_note", {"name": "a.txt"})  # missing content


def test_config_validation_rejects_a_bad_transport(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"servers": [{"name": "x", "transport": "carrier-pigeon"}]}))
    with pytest.raises(Exception):
        load_configs(path)


def test_unlisted_tools_default_to_high_risk():
    config = MCPServerConfig(name="s", command="python", allowed_tools=None)
    policy = config.policy_for("anything")
    assert policy.risk == "high"
    assert MCPToolPolicy().risk == "high"
