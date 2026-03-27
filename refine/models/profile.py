"""Pydantic models for refinement profile configuration.

Profiles are loaded from YAML files on disk and validated against these
schemas at startup. A malformed profile produces a specific error and
prevents execution — the system never runs with invalid configuration.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class DecompositionStrategy(str, Enum):
    QUESTION_TREE = "question_tree"
    CONSTRAINT_MAP = "constraint_map"
    STAKEHOLDER_MAP = "stakeholder_map"
    GOAL_DECOMPOSITION = "goal_decomposition"


class RefinementStyle(str, Enum):
    ADDITIVE = "additive"
    ELIMINATIVE = "eliminative"
    DIALECTICAL = "dialectical"
    STRESS_TEST = "stress_test"


class EscalationStrategy(str, Enum):
    START_CHEAP = "start_cheap"
    FIXED = "fixed"
    ADAPTIVE = "adaptive"


class QualityTier(str, Enum):
    QUICK = "quick"
    STANDARD = "standard"
    THOROUGH = "thorough"


class AxisLevel(BaseModel):
    """A single level description for an evaluation axis."""

    level: int = Field(ge=1, le=4)
    description: str


class AxisDefinition(BaseModel):
    """Definition of a single evaluation axis within a profile."""

    description: str
    levels: dict[int, str] = Field(
        description="Mapping of level number (1-4) to level description"
    )
    target: int = Field(ge=1, le=4, description="Minimum acceptable level (standard tier)")
    weight: float = Field(default=1.0, gt=0.0, description="Relative importance weight")
    hard_fail: bool = Field(
        default=False,
        description="If true, loop cannot exit until this axis passes",
    )

    @field_validator("levels")
    @classmethod
    def validate_levels(cls, v: dict[int, str]) -> dict[int, str]:
        expected = {1, 2, 3, 4}
        if set(v.keys()) != expected:
            msg = f"Axis must define exactly levels 1-4, got {sorted(v.keys())}"
            raise ValueError(msg)
        return v

    @model_validator(mode="after")
    def target_within_levels(self) -> AxisDefinition:
        if self.target not in self.levels:
            msg = f"Target {self.target} not in defined levels"
            raise ValueError(msg)
        return self


class DecompositionConfig(BaseModel):
    strategy: DecompositionStrategy
    max_sub_tasks: int = Field(default=8, ge=1, le=20)


class LoopConfig(BaseModel):
    max_iterations: int = Field(default=5, ge=1, le=20)
    diminishing_returns_threshold: float = Field(default=0.05, ge=0.0, le=1.0)
    diminishing_returns_patience: int = Field(default=2, ge=1, le=10)
    refinement_style: RefinementStyle = RefinementStyle.ADDITIVE
    min_target_floor: int = Field(default=2, ge=1, le=4)


class ModelConfig(BaseModel):
    provider: str
    model: str
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=1)


class ModelsConfig(BaseModel):
    generation: ModelConfig
    evaluation: ModelConfig
    synthesis: ModelConfig


class BudgetConfig(BaseModel):
    max_per_iteration_usd: float = Field(default=0.50, ge=0.0)
    max_per_loop_usd: float = Field(default=3.00, ge=0.0)
    escalation_strategy: EscalationStrategy = EscalationStrategy.START_CHEAP


class ProfileConfig(BaseModel):
    """Complete refinement profile configuration, loaded from profile.yaml."""

    name: str
    description: str
    version: int = Field(default=1, ge=1)
    axes: dict[str, AxisDefinition]
    decomposition: DecompositionConfig
    loop: LoopConfig
    models: ModelsConfig
    budget: BudgetConfig

    @model_validator(mode="after")
    def at_least_one_hard_fail(self) -> ProfileConfig:
        has_hard_fail = any(axis.hard_fail for axis in self.axes.values())
        if not has_hard_fail:
            msg = "Profile must define at least one hard-fail axis"
            raise ValueError(msg)
        return self

    def get_tier_targets(self, tier: QualityTier) -> dict[str, int]:
        """Compute axis targets adjusted for the selected quality tier."""
        targets = {}
        for name, axis in self.axes.items():
            if tier == QualityTier.QUICK:
                targets[name] = max(axis.target - 1, self.loop.min_target_floor)
            elif tier == QualityTier.THOROUGH:
                targets[name] = min(axis.target + 1, 4)
            else:
                targets[name] = axis.target
        return targets

    def get_max_iterations(self, tier: QualityTier) -> int:
        """Compute max iterations adjusted for the selected quality tier."""
        base = self.loop.max_iterations
        if tier == QualityTier.QUICK:
            return min(base, 2)
        if tier == QualityTier.THOROUGH:
            return -(-base * 3 // 2)  # ceiling division: base * 1.5 rounded up
        return base

    def get_budget(self, tier: QualityTier) -> float:
        """Compute per-loop budget adjusted for the selected quality tier."""
        base = self.budget.max_per_loop_usd
        if tier == QualityTier.QUICK:
            return base * 0.5
        if tier == QualityTier.THOROUGH:
            return base * 2.0
        return base


# --- Template variable contracts ---

TEMPLATE_VARIABLES: dict[str, set[str]] = {
    "decomposition.md": {"prompt", "file_content", "max_sub_tasks", "strategy"},
    "generation.md": {
        "prompt",
        "file_content",
        "decomposition_summary",
        "sub_tasks",
        "current_sub_task",
    },
    "evaluation.md": {
        "prompt",
        "decomposition_summary",
        "current_output",
        "axes_definitions",
        "tier_targets",
    },
    "refinement.md": {
        "prompt",
        "file_content",
        "decomposition_summary",
        "sub_tasks",
        "current_sub_task",
        "current_output",
        "evaluation_feedback",
        "priority_refinement",
        "refinement_style",
        # Eliminative-specific
        "eliminated_candidates",
        # Stress-test-specific
        "assumption_to_challenge",
    },
    "synthesis.md": {
        "prompt",
        "decomposition_summary",
        "sub_task_outputs",
        "final_evaluation",
    },
}

REQUIRED_TEMPLATE_FILES = list(TEMPLATE_VARIABLES.keys())


def load_profile(profile_dir: Path) -> ProfileConfig:
    """Load and validate a profile from a directory on disk.

    Raises ValueError with specific messages on validation failure.
    """
    yaml_path = profile_dir / "profile.yaml"
    if not yaml_path.exists():
        msg = f"Missing profile.yaml in {profile_dir}"
        raise ValueError(msg)

    with open(yaml_path) as f:
        raw = yaml.safe_load(f)

    if not isinstance(raw, dict):
        msg = f"profile.yaml in {profile_dir} is not a valid YAML mapping"
        raise ValueError(msg)

    # Validate all required template files exist
    for template_name in REQUIRED_TEMPLATE_FILES:
        template_path = profile_dir / template_name
        if not template_path.exists():
            msg = f"Missing template file: {template_name} in {profile_dir}"
            raise ValueError(msg)

    return ProfileConfig(**raw)
