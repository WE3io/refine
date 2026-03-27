"""Error types for the refinement loop orchestrator.

Each error type maps to a specific failure mode documented in the spec.
Errors carry enough context to produce actionable user-facing messages.
"""

from __future__ import annotations


class RefineError(Exception):
    """Base error for all refinement loop failures."""


class ProfileError(RefineError):
    """Profile configuration is invalid or incomplete.

    Raised during profile validation at startup. Contains the specific
    file, field, and problem to help the user fix their profile.
    """

    def __init__(self, profile_name: str, detail: str) -> None:
        self.profile_name = profile_name
        self.detail = detail
        super().__init__(f"Profile '{profile_name}': {detail}")


class BudgetExhaustedError(RefineError):
    """The cost budget has been exhausted before quality targets were met.

    This is a controlled termination, not a crash. The loop returns the
    best output so far with metadata indicating early termination.
    """

    def __init__(self, spent_usd: float, budget_usd: float, iteration: int) -> None:
        self.spent_usd = spent_usd
        self.budget_usd = budget_usd
        self.iteration = iteration
        super().__init__(
            f"Budget exhausted at iteration {iteration}: "
            f"${spent_usd:.2f} spent of ${budget_usd:.2f} budget"
        )


class LLMCallError(RefineError):
    """An LLM API call failed after all retries.

    Wraps the underlying provider error with context about which phase
    and iteration the failure occurred in.
    """

    def __init__(self, phase: str, iteration: int | None, detail: str) -> None:
        self.phase = phase
        self.iteration = iteration
        self.detail = detail
        super().__init__(f"LLM call failed in {phase} (iteration {iteration}): {detail}")


class StructuredOutputError(RefineError):
    """The LLM response could not be parsed into the expected Pydantic model.

    This occurs after all retry attempts (with validation error feedback)
    have been exhausted.
    """

    def __init__(self, model_name: str, errors: str) -> None:
        self.model_name = model_name
        self.errors = errors
        super().__init__(
            f"Failed to parse LLM response as {model_name} after retries: {errors}"
        )


class ContextOverflowError(RefineError):
    """The accumulated context exceeds the model's context window.

    Raised when even after summarisation and truncation, the prompt
    still exceeds the model's capacity.
    """

    def __init__(self, estimated_tokens: int, limit_tokens: int, model: str) -> None:
        self.estimated_tokens = estimated_tokens
        self.limit_tokens = limit_tokens
        self.model = model
        super().__init__(
            f"Context overflow for {model}: {estimated_tokens} tokens "
            f"estimated, limit is {limit_tokens}"
        )


class InputTooLargeError(RefineError):
    """The input prompt + file content is too large relative to the model's context window.

    This is a pre-flight check warning. Can be overridden with --force.
    """

    def __init__(self, input_tokens: int, limit_tokens: int, threshold_pct: float) -> None:
        self.input_tokens = input_tokens
        self.limit_tokens = limit_tokens
        self.threshold_pct = threshold_pct
        super().__init__(
            f"Input is {input_tokens} tokens, exceeding {threshold_pct:.0%} "
            f"of {limit_tokens} token context window. "
            f"Use --force to proceed anyway."
        )
