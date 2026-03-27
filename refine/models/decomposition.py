"""Pydantic models for the decomposition phase.

The decomposition phase breaks a complex prompt into sub-tasks that the
loop will generate, evaluate, and refine independently. The DecompositionResult
determines the structure of the final output.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class SubTask(BaseModel):
    """A single sub-task identified during decomposition."""

    id: str = Field(description="Short identifier, e.g. 'market_sizing' or 'competitor_map'")
    title: str = Field(description="Human-readable title for this sub-task")
    description: str = Field(
        description="What this sub-task should cover — scope and boundaries"
    )
    dependencies: list[str] = Field(
        default_factory=list,
        description="IDs of sub-tasks that should be completed before this one",
    )
    order: int = Field(ge=1, description="Suggested execution order (1 = first)")


class DecompositionResult(BaseModel):
    """Structured output from the decomposition phase.

    This is produced by a single LLM call at the start of the loop and
    determines the structure of all subsequent generation and evaluation.
    """

    summary: str = Field(
        description="One-sentence summary of the overall task as understood"
    )
    sub_tasks: list[SubTask] = Field(
        min_length=1,
        description="Ordered list of sub-tasks to address",
    )
    scope_notes: str = Field(
        description=(
            "Anything explicitly excluded from scope, or assumptions made "
            "about the task boundaries"
        )
    )
