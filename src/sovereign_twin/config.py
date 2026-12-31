"""Environment-driven configuration.

No credential has a default and none is ever logged. Everything is read once,
at the composition root, and passed down explicitly.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ConfigurationError


def _env(env: dict[str, str], name: str, default: str | None = None) -> str | None:
    value = env.get(name, default)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _flag(env: dict[str, str], name: str, default: bool) -> bool:
    raw = _env(env, name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Resolved configuration for one runtime instance."""

    data_dir: Path
    db_path: Path
    checkpoint_path: Path
    artifacts_dir: Path
    log_level: str
    log_json: bool
    provider_order: tuple[str, ...]
    gemini_api_key: str | None
    gemini_model: str
    gemini_base_url: str
    gemini_timeout_s: float
    openrouter_api_key: str | None
    openrouter_model: str
    openrouter_base_url: str
    groq_api_key: str | None
    groq_model: str
    groq_base_url: str
    localtest_enabled: bool
    localtest_mode: str
    ollama_host: str
    ollama_model: str
    ollama_timeout_s: float
    mcp_config_path: Path | None
    mcp_tool_timeout_s: float
    browser_headless: bool
    browser_timeout_ms: int
    approvals_enabled: bool
    tool_timeout_s: float
    openhands_mode: str
    openhands_workspace: Path
    openhands_host: str | None
    openhands_api_key: str | None
    openhands_base_url: str | None
    openhands_max_iterations: int
    extra: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None, *, root: Path | None = None) -> "Settings":
        env = dict(os.environ if env is None else env)
        base = Path(root or env.get("ST_ROOT") or Path.cwd())

        def path(name: str, default: str) -> Path:
            raw = _env(env, name, default) or default
            p = Path(raw)
            return p if p.is_absolute() else (base / p)

        data_dir = path("ST_DATA_DIR", "./data")
        order_raw = _env(env, "ST_PROVIDER_ORDER", "groq,openrouter,gemini,ollama") or "groq,openrouter,gemini,ollama"
        order = tuple(part.strip() for part in order_raw.split(",") if part.strip())
        if not order:
            raise ConfigurationError("ST_PROVIDER_ORDER is empty; at least one provider must be configured")

        return cls(
            data_dir=data_dir,
            db_path=path("ST_DB_PATH", str(data_dir / "sovereign-twin.db")),
            checkpoint_path=path("ST_CHECKPOINT_PATH", str(data_dir / "checkpoints.db")),
            artifacts_dir=path("ST_ARTIFACTS_DIR", "./artifacts"),
            log_level=(_env(env, "ST_LOG_LEVEL", "INFO") or "INFO").upper(),
            log_json=(_env(env, "ST_LOG_FORMAT", "json") or "json").lower() != "console",
            provider_order=order,
            gemini_api_key=_env(env, "ST_GEMINI_API_KEY"),
            gemini_model=_env(env, "ST_GEMINI_MODEL", "gemini-flash-lite-latest") or "gemini-flash-lite-latest",
            gemini_base_url=(_env(env, "ST_GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta")
                             or "https://generativelanguage.googleapis.com/v1beta").rstrip("/"),
            gemini_timeout_s=float(_env(env, "ST_GEMINI_TIMEOUT_S", "90") or 90),
            openrouter_api_key=_env(env, "ST_OPENROUTER_API_KEY"),
            openrouter_model=_env(env, "ST_OPENROUTER_MODEL", "nvidia/nemotron-3.5-super-vl:free")
            or "nvidia/nemotron-3.5-super-vl:free",
            openrouter_base_url=(_env(env, "ST_OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
                                 or "https://openrouter.ai/api/v1").rstrip("/"),
            groq_api_key=_env(env, "ST_GROQ_API_KEY"),
            groq_model=_env(env, "ST_GROQ_MODEL", "qwen/qwen3.8-27b") or "qwen/qwen3.8-27b",
            groq_base_url=(_env(env, "ST_GROQ_BASE_URL", "https://api.groq.com/openai/v1")
                           or "https://api.groq.com/openai/v1").rstrip("/"),
            localtest_enabled=_flag(env, "ST_LOCALTEST_ENABLED", False),
            localtest_mode=_env(env, "ST_LOCALTEST_MODE", "normal") or "normal",
            ollama_host=(_env(env, "ST_OLLAMA_HOST", "http://127.0.0.1:11434") or "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=_env(env, "ST_OLLAMA_MODEL", "qwen2.5:0.5b") or "qwen2.5:0.5b",
            ollama_timeout_s=float(_env(env, "ST_OLLAMA_TIMEOUT_S", "120") or 120),
            mcp_config_path=(path("ST_MCP_CONFIG", "./config/mcp-servers.example.json")
                             if _env(env, "ST_MCP_CONFIG") else None),
            mcp_tool_timeout_s=float(_env(env, "ST_MCP_TOOL_TIMEOUT_S", "30") or 30),
            browser_headless=_flag(env, "ST_BROWSER_HEADLESS", True),
            browser_timeout_ms=int(_env(env, "ST_BROWSER_TIMEOUT_MS", "30000") or 30000),
            approvals_enabled=_flag(env, "ST_APPROVALS_ENABLED", True),
            tool_timeout_s=float(_env(env, "ST_TOOL_TIMEOUT_S", "120") or 120),
            openhands_mode=(_env(env, "ST_OPENHANDS_MODE", "local") or "local").lower(),
            openhands_workspace=path("ST_OPENHANDS_WORKSPACE", str(data_dir / "software")),
            openhands_host=_env(env, "ST_OPENHANDS_HOST"),
            openhands_api_key=_env(env, "ST_OPENHANDS_API_KEY"),
            openhands_base_url=_env(env, "ST_OPENHANDS_BASE_URL"),
            openhands_max_iterations=int(_env(env, "ST_OPENHANDS_MAX_ITERATIONS", "30") or 30),
        )

    def ensure_directories(self) -> None:
        for directory in (self.data_dir, self.artifacts_dir, self.db_path.parent,
                          self.checkpoint_path.parent, self.openhands_workspace):
            directory.mkdir(parents=True, exist_ok=True)

    def redacted(self) -> dict[str, object]:
        """Configuration summary safe to log or print."""
        return {
            "data_dir": str(self.data_dir),
            "db_path": str(self.db_path),
            "checkpoint_path": str(self.checkpoint_path),
            "provider_order": list(self.provider_order),
            "gemini_model": self.gemini_model,
            "gemini_key_present": bool(self.gemini_api_key),
            "gemini_model": self.gemini_model,
            "openrouter_model": self.openrouter_model,
            "openrouter_key_present": bool(self.openrouter_api_key),
            "groq_model": self.groq_model,
            "groq_key_present": bool(self.groq_api_key),
            "ollama_host": self.ollama_host,
            "ollama_model": self.ollama_model,
            "mcp_config": str(self.mcp_config_path) if self.mcp_config_path else None,
            "browser_headless": self.browser_headless,
            "approvals_enabled": self.approvals_enabled,
            "openhands_mode": self.openhands_mode,
            "openhands_workspace": str(self.openhands_workspace),
            "openhands_host": self.openhands_host,
        }
