"""Global configuration for the refinement loop orchestrator.

API keys are read from environment variables. Profile directories are
discovered from a configurable base path. All configuration is validated
at startup — the system fails fast on missing keys or bad paths.

Auth resolution order for Anthropic:
  1. ANTHROPIC_API_KEY (standard API key)
  2. ANTHROPIC_AUTH_TOKEN (OAuth token — e.g. from `claude setup-token`)
  3. CLAUDE_CODE_OAUTH_TOKEN (Claude CLI OAuth — auto-set inside Claude Code)
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _is_oauth_token(value: str) -> bool:
    """Return True if value looks like an OAuth token rather than a standard API key."""
    return value.startswith("sk-ant-oat")


def _resolve_anthropic_auth() -> tuple[str, str]:
    """Resolve Anthropic credentials from all supported sources.

    Returns (api_key, auth_token) — exactly one will be non-empty.
    OAuth tokens (sk-ant-oat*) must be sent via auth_token, not api_key.
    """
    # 1. Explicit API key
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if api_key:
        if _is_oauth_token(api_key):
            return "", api_key
        return api_key, ""

    # 2. Explicit auth token
    auth_token = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
    if auth_token:
        return "", auth_token

    # 3. Claude CLI OAuth
    oauth = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")
    if oauth:
        return "", oauth

    return "", ""


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="REFINE_",
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # API keys
    anthropic_api_key: str = Field(default_factory=lambda: _resolve_anthropic_auth()[0])
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")

    # Paths
    profiles_dir: Path = Field(
        default=Path("profiles"),
        description="Directory containing refinement profile subdirectories",
    )
    log_dir: Path = Field(
        default=Path(".refine/logs"),
        description="Directory for structured JSON log files",
    )
    recovery_dir: Path = Field(
        default=Path(".refine/recovery"),
        description="Directory for partial completion recovery state",
    )

    # Defaults
    default_tier: str = Field(default="standard")
    default_profile: str = Field(default="deep-research")


# Context window sizes per model (in tokens)
MODEL_CONTEXT_LIMITS: dict[str, int] = {
    "claude-opus-4-6": 200_000,
    "claude-sonnet-4-6": 200_000,
    "claude-haiku-4-5": 200_000,
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
}

# Input size threshold — warn if input exceeds this fraction of context window
INPUT_SIZE_THRESHOLD = 0.40

# Context compaction threshold — summarise if context exceeds this fraction
CONTEXT_COMPACTION_THRESHOLD = 0.80


def _load_env_file_value(key_name: str) -> str:
    """Read a single key from .env file, returning empty string if absent."""
    env_path = Path(".env")
    if not env_path.is_file():
        return ""
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == key_name:
            return value.strip().strip("\"'")
    return ""


def ensure_api_key_env() -> None:
    """Ensure Anthropic credentials are in os.environ for PydanticAI.

    Only promotes *standard* API keys (sk-ant-api*) to ANTHROPIC_API_KEY.
    OAuth tokens (sk-ant-oat*) are NOT promoted — they don't work with
    the Anthropic API directly. Instead, the LLM layer auto-falls back
    to `claude -p` (Claude Code CLI) when no valid API key is present
    and the CLI is available.

    Also loads from .env since PydanticAI reads os.environ directly.

    Must be called once at startup, before any LLM call is made.
    """
    # Clear any OAuth token mistakenly placed in ANTHROPIC_API_KEY
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if api_key and _is_oauth_token(api_key):
        del os.environ["ANTHROPIC_API_KEY"]
        return

    # Already have a valid API key?
    if os.environ.get("ANTHROPIC_API_KEY"):
        return

    # Try .env file — only promote standard API keys
    for env_key in ("ANTHROPIC_API_KEY",):
        value = _load_env_file_value(env_key)
        if value and not _is_oauth_token(value):
            os.environ["ANTHROPIC_API_KEY"] = value
            return


def get_settings() -> Settings:
    """Load and return application settings.

    This is called once at startup and the result is passed through
    the application via dependency injection, not imported as a global.
    """
    ensure_api_key_env()
    return Settings()
