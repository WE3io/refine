"""Pydantic models for audit trail / structured logging.

Every run produces a complete trace: prompts sent, responses received,
evaluation scores per axis, cost per call, and decision rationale at
each loop step. These traces are stored as JSON log files.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, Field

from refine.models.evaluation import EvaluationResult


class TerminationReason(str, Enum):
    QUALITY_THRESHOLD_REACHED = "quality_threshold_reached"
    BUDGET_EXHAUSTED = "budget_exhausted"
    DIMINISHING_RETURNS = "diminishing_returns"
    ITERATION_CAP = "iteration_cap"
    ERROR = "error"


class LLMCallRecord(BaseModel):
    """Record of a single LLM API call."""

    phase: str = Field(description="decomposition | generation | evaluation | refinement | synthesis")
    iteration: int | None = Field(default=None, description="Loop iteration (None for setup/teardown)")
    model: str
    provider: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)
    duration_seconds: float = Field(ge=0.0)
    retries: int = Field(default=0, ge=0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IterationRecord(BaseModel):
    """Record of a single loop iteration."""

    iteration: int = Field(ge=1)
    evaluation: EvaluationResult
    aggregate_score: float = Field(ge=0.0, le=1.0)
    improvement_delta: float | None = Field(
        default=None, description="Change in aggregate score from previous iteration"
    )
    decision: str = Field(description="CONTINUE or STOP")
    decision_reason: str = Field(description="Why the loop continued or stopped")
    llm_calls: list[LLMCallRecord] = Field(default_factory=list)
    cumulative_cost_usd: float = Field(ge=0.0)


class RunTrace(BaseModel):
    """Complete trace of a refinement run."""

    run_id: str
    started_at: datetime
    completed_at: datetime | None = None
    profile: str
    tier: str
    prompt: str
    file_input: str | None = None
    iterations: list[IterationRecord] = Field(default_factory=list)
    decomposition_call: LLMCallRecord | None = None
    synthesis_call: LLMCallRecord | None = None
    termination_reason: TerminationReason | None = None
    total_cost_usd: float = Field(default=0.0, ge=0.0)
    total_duration_seconds: float = Field(default=0.0, ge=0.0)
    axes_final: dict[str, int] | None = Field(
        default=None, description="Final score per axis"
    )
    axes_targets: dict[str, int] | None = Field(
        default=None, description="Target per axis for the selected tier"
    )
