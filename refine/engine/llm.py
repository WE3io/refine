"""LLM call abstraction layer.

Wraps PydanticAI agent calls with retry logic, cost tracking, and
structured output enforcement. This is the single point through which
all LLM interactions pass.

Supports three Anthropic auth paths:
  1. ANTHROPIC_API_KEY  → standard PydanticAI agent
  2. ANTHROPIC_AUTH_TOKEN → PydanticAI with pre-built AsyncAnthropic(auth_token=...)
  3. claude-code provider → shells out to `claude -p` (uses Claude Code's own auth)
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from typing import TypeVar

import structlog
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.providers.anthropic import AnthropicProvider

from refine.errors import LLMCallError, StructuredOutputError
from refine.models.cost import CostTracker, estimate_cost
from refine.models.profile import ModelConfig
from refine.models.trace import LLMCallRecord

logger = structlog.get_logger()

T = TypeVar("T", bound=BaseModel)

# Max retries for transient failures
MAX_RETRIES = 3
# Backoff base for exponential retry (seconds)
BACKOFF_BASE = 1.0
BACKOFF_FACTOR = 4.0


def _use_claude_code_provider(config: ModelConfig) -> bool:
    """Return True if we should shell out to `claude -p` for this call."""
    return (
        config.provider == "claude-code"
        or (
            config.provider == "anthropic"
            and not os.environ.get("ANTHROPIC_API_KEY")
            and not os.environ.get("ANTHROPIC_AUTH_TOKEN")
            and shutil.which("claude") is not None
        )
    )


async def _call_claude_cli(
    prompt: str,
    model: str,
    max_tokens: int,
) -> tuple[str, int, int, float]:
    """Call `claude -p` and return (text, input_tokens, output_tokens, cost_usd)."""
    cmd = [
        "claude", "-p",
        "--output-format", "json",
        "--model", model,
        "--max-turns", "1",
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(prompt.encode()),
            timeout=300,  # 5 min — generous but not infinite
        )
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("claude -p timed out after 300s")

    if proc.returncode != 0:
        raise RuntimeError(f"claude -p exited {proc.returncode}: {stderr.decode()}")

    data = json.loads(stdout.decode())
    if data.get("is_error"):
        raise RuntimeError(f"claude -p error: {data.get('result', 'unknown')}")

    text = data.get("result", "")
    usage = data.get("usage", {})
    input_tokens = usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    output_tokens = usage.get("output_tokens", 0)
    cost_usd = data.get("total_cost_usd", 0.0)

    return text, input_tokens, output_tokens, cost_usd


def _build_model(config: ModelConfig) -> str:
    """Build the PydanticAI model from profile config.

    For Anthropic with OAuth tokens, returns an AnthropicProvider with a
    pre-configured client (since PydanticAI doesn't support auth_token natively).
    For everything else, returns the standard model name string.
    """
    if config.provider == "anthropic":
        auth_token = os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
        if auth_token:
            from anthropic import AsyncAnthropic
            client = AsyncAnthropic(auth_token=auth_token)
            provider = AnthropicProvider(anthropic_client=client)
            from pydantic_ai.models.anthropic import AnthropicModel
            return AnthropicModel(config.model, provider=provider)
        return f"anthropic:{config.model}"
    if config.provider == "openai":
        return f"openai:{config.model}"
    if config.provider == "ollama":
        return f"ollama:{config.model}"
    return config.model


async def call_llm_structured(
    prompt: str,
    output_type: type[T],
    model_config: ModelConfig,
    cost_tracker: CostTracker,
    phase: str,
    iteration: int | None = None,
) -> tuple[T, LLMCallRecord]:
    """Make a structured output LLM call with retries and cost tracking.

    Used for decomposition and evaluation phases where the output must
    conform to a Pydantic model.

    Returns the parsed result and a call record for the audit trail.
    """
    use_cli = _use_claude_code_provider(model_config)
    model_name = None if use_cli else _build_model(model_config)
    last_error: Exception | None = None

    # Build a schema hint so claude -p returns parseable JSON
    schema_hint = ""
    if use_cli:
        schema = output_type.model_json_schema()
        schema_hint = (
            f"\n\nYou MUST respond with ONLY a JSON object (no markdown fences, no commentary) "
            f"conforming to this schema:\n{json.dumps(schema, indent=2)}"
        )

    for attempt in range(MAX_RETRIES):
        start_time = time.monotonic()
        try:
            if use_cli:
                raw_text, input_tokens, output_tokens, cli_cost = await _call_claude_cli(
                    prompt=prompt + schema_hint,
                    model=model_config.model,
                    max_tokens=model_config.max_tokens,
                )
                duration = time.monotonic() - start_time

                # Strip markdown fences if present
                text = raw_text.strip()
                if text.startswith("```"):
                    text = "\n".join(text.split("\n")[1:])
                if text.endswith("```"):
                    text = "\n".join(text.split("\n")[:-1])
                text = text.strip()

                parsed = output_type.model_validate_json(text)

                cost = cost_tracker.record_call(
                    model=model_config.model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    phase=phase,
                    iteration=iteration,
                )

                record = LLMCallRecord(
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    provider="claude-code",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost,
                    duration_seconds=duration,
                    retries=attempt,
                )

                logger.info(
                    "llm_call_success",
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    provider="claude-code",
                    tokens=input_tokens + output_tokens,
                    cost_usd=f"{cost:.4f}",
                    duration_s=f"{duration:.1f}",
                    attempt=attempt + 1,
                )

                return parsed, record

            else:
                agent = Agent(
                    model_name,
                    output_type=output_type,
                    retries=3,
                    model_settings={
                        "temperature": model_config.temperature,
                        "max_tokens": model_config.max_tokens,
                    },
                )
                result = await agent.run(prompt)

                duration = time.monotonic() - start_time

                # Extract token usage from result
                input_tokens = result.usage().input_tokens or 0
                output_tokens = result.usage().output_tokens or 0

                cost = cost_tracker.record_call(
                    model=model_config.model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    phase=phase,
                    iteration=iteration,
                )

                record = LLMCallRecord(
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    provider=model_config.provider,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost,
                    duration_seconds=duration,
                    retries=attempt,
                )

                logger.info(
                    "llm_call_success",
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    tokens=input_tokens + output_tokens,
                    cost_usd=f"{cost:.4f}",
                    duration_s=f"{duration:.1f}",
                    attempt=attempt + 1,
                )

                return result.output, record

        except UnexpectedModelBehavior as e:
            last_error = e
            logger.warning(
                "llm_structured_output_retry",
                phase=phase,
                iteration=iteration,
                attempt=attempt + 1,
                error=str(e),
            )
            if attempt < MAX_RETRIES - 1:
                wait = BACKOFF_BASE * (BACKOFF_FACTOR ** attempt)
                time.sleep(wait)  # noqa: ASYNC — intentional sync sleep for rate limiting
                continue

        except Exception as e:
            last_error = e
            # Check if it's a transient error worth retrying
            err_str = str(e).lower()
            is_transient = any(
                marker in err_str
                for marker in ["rate limit", "500", "502", "503", "timeout", "connection"]
            )
            if is_transient and attempt < MAX_RETRIES - 1:
                wait = BACKOFF_BASE * (BACKOFF_FACTOR ** attempt)
                logger.warning(
                    "llm_call_retry",
                    phase=phase,
                    iteration=iteration,
                    attempt=attempt + 1,
                    error=str(e),
                    wait_s=wait,
                )
                time.sleep(wait)  # noqa: ASYNC
                continue
            break

    # All retries exhausted
    if isinstance(last_error, UnexpectedModelBehavior):
        raise StructuredOutputError(output_type.__name__, str(last_error))
    raise LLMCallError(phase, iteration, str(last_error))


async def call_llm_text(
    prompt: str,
    model_config: ModelConfig,
    cost_tracker: CostTracker,
    phase: str,
    iteration: int | None = None,
) -> tuple[str, LLMCallRecord]:
    """Make a free-text LLM call with retries and cost tracking.

    Used for generation, refinement, and synthesis phases where the
    output is markdown text, not structured data.

    Returns the text response and a call record for the audit trail.
    """
    use_cli = _use_claude_code_provider(model_config)
    model_name = None if use_cli else _build_model(model_config)
    last_error: Exception | None = None

    for attempt in range(MAX_RETRIES):
        start_time = time.monotonic()
        try:
            if use_cli:
                text, input_tokens, output_tokens, cli_cost = await _call_claude_cli(
                    prompt=prompt,
                    model=model_config.model,
                    max_tokens=model_config.max_tokens,
                )
                duration = time.monotonic() - start_time

                cost = cost_tracker.record_call(
                    model=model_config.model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    phase=phase,
                    iteration=iteration,
                )

                record = LLMCallRecord(
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    provider="claude-code",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost,
                    duration_seconds=duration,
                    retries=attempt,
                )

                logger.info(
                    "llm_call_success",
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    provider="claude-code",
                    tokens=input_tokens + output_tokens,
                    cost_usd=f"{cost:.4f}",
                    duration_s=f"{duration:.1f}",
                )

                return text, record

            else:
                agent = Agent(
                    model_name,
                    model_settings={
                        "temperature": model_config.temperature,
                        "max_tokens": model_config.max_tokens,
                    },
                )
                result = await agent.run(prompt)

                duration = time.monotonic() - start_time

                input_tokens = result.usage().input_tokens or 0
                output_tokens = result.usage().output_tokens or 0

                cost = cost_tracker.record_call(
                    model=model_config.model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    phase=phase,
                    iteration=iteration,
                )

                record = LLMCallRecord(
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    provider=model_config.provider,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost,
                    duration_seconds=duration,
                    retries=attempt,
                )

                logger.info(
                    "llm_call_success",
                    phase=phase,
                    iteration=iteration,
                    model=model_config.model,
                    tokens=input_tokens + output_tokens,
                    cost_usd=f"{cost:.4f}",
                    duration_s=f"{duration:.1f}",
                )

                return result.output, record

        except Exception as e:
            last_error = e
            err_str = str(e).lower()
            is_transient = any(
                marker in err_str
                for marker in ["rate limit", "500", "502", "503", "timeout", "connection"]
            )
            if is_transient and attempt < MAX_RETRIES - 1:
                wait = BACKOFF_BASE * (BACKOFF_FACTOR ** attempt)
                logger.warning(
                    "llm_call_retry",
                    phase=phase,
                    iteration=iteration,
                    attempt=attempt + 1,
                    error=str(e),
                    wait_s=wait,
                )
                time.sleep(wait)  # noqa: ASYNC
                continue
            break

    raise LLMCallError(phase, iteration, str(last_error))
