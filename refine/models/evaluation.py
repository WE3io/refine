"""Pydantic models for the evaluation phase.

These models define the structured output contract between the LLM evaluator
and the loop engine. The LLM produces AxisEvaluation + EvaluationResult;
the engine computes aggregate scores and iteration metadata separately.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AxisEvaluation(BaseModel):
    """Evaluation of a single quality axis by the LLM evaluator."""

    axis: str = Field(description="Name of the evaluation axis")
    score: int = Field(ge=1, le=4, description="Current level (1-4)")
    target: int = Field(ge=1, le=4, description="Target level for this tier")
    passed: bool = Field(description="Whether score >= target")
    feedback: str = Field(
        description=(
            "Specific, actionable feedback for refinement. "
            "Must identify concrete gaps, not vague suggestions."
        )
    )
    evidence: str = Field(
        description=(
            "Direct reference to content in the output "
            "that supports this score (quote or cite specific sections)"
        )
    )


class EvaluationResult(BaseModel):
    """Structured evaluation output from the LLM evaluator.

    Note: iteration number and aggregate_score are NOT produced by the LLM.
    They are computed by the loop engine after receiving this result.
    This keeps the evaluation prompt focused on qualitative assessment.
    """

    axes: list[AxisEvaluation]
    all_passed: bool = Field(description="Whether all axes meet their targets")
    hard_fail_passed: bool = Field(
        description="Whether all hard-fail axes meet their targets"
    )
    priority_refinement: str = Field(
        description="Which axis to prioritise in next iteration and why"
    )
    overall_feedback: str = Field(
        description=(
            "Summary assessment: what is strongest, what is weakest, "
            "and what single change would most improve quality"
        )
    )


class ScoredEvaluation(BaseModel):
    """Evaluation result enriched with engine-computed metadata.

    This is what the loop engine works with internally. It wraps the
    LLM-produced EvaluationResult with iteration tracking and scoring.
    """

    iteration: int = Field(ge=1, description="Which iteration produced this evaluation")
    result: EvaluationResult
    aggregate_score: float = Field(
        ge=0.0, le=1.0, description="Weighted mean score normalised to 0-1"
    )
    cost_usd: float = Field(ge=0.0, description="Cumulative cost up to this iteration")
