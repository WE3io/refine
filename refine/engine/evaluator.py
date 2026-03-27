"""Evaluation phase — the system's core differentiator.

A separate LLM call reviews the current output against the profile's
evaluation criteria. Uses a different model from generation where possible.
Produces a structured EvaluationResult with per-axis scores and feedback.
"""

from __future__ import annotations

from jinja2 import Environment

from refine.engine.llm import call_llm_structured
from refine.engine.templates import render_template
from refine.models.cost import CostTracker
from refine.models.evaluation import EvaluationResult
from refine.models.profile import ProfileConfig, QualityTier
from refine.models.trace import LLMCallRecord


def _format_axes_definitions(profile: ProfileConfig, tier: QualityTier) -> str:
    """Format axis definitions and targets for the evaluation prompt."""
    targets = profile.get_tier_targets(tier)
    lines = []
    for name, axis in profile.axes.items():
        target = targets[name]
        hard_fail_marker = " [HARD-FAIL — must pass]" if axis.hard_fail else ""
        lines.append(f"### {name}{hard_fail_marker}")
        lines.append(f"Description: {axis.description}")
        lines.append(f"Target level: {target}")
        lines.append(f"Weight: {axis.weight}")
        for level_num in sorted(axis.levels.keys()):
            marker = " ← TARGET" if level_num == target else ""
            lines.append(f"  {level_num}: {axis.levels[level_num]}{marker}")
        lines.append("")
    return "\n".join(lines)


async def evaluate(
    current_output: str,
    prompt: str,
    decomposition_summary: str,
    profile: ProfileConfig,
    tier: QualityTier,
    template_env: Environment,
    cost_tracker: CostTracker,
    iteration: int,
) -> tuple[EvaluationResult, LLMCallRecord]:
    """Run the evaluation phase.

    Uses near-zero temperature for deterministic assessment.
    Uses a deliberately different model from generation for independence.
    """
    axes_defs = _format_axes_definitions(profile, tier)
    targets = profile.get_tier_targets(tier)
    tier_targets_str = ", ".join(f"{k}: {v}" for k, v in targets.items())

    rendered = render_template(
        template_env,
        "evaluation.md",
        profile.name,
        prompt=prompt,
        decomposition_summary=decomposition_summary,
        current_output=current_output,
        axes_definitions=axes_defs,
        tier_targets=tier_targets_str,
    )

    result, record = await call_llm_structured(
        prompt=rendered,
        output_type=EvaluationResult,
        model_config=profile.models.evaluation,
        cost_tracker=cost_tracker,
        phase="evaluation",
        iteration=iteration,
    )

    # Inject the correct targets into each axis evaluation
    # (the LLM should set these, but we enforce correctness)
    for axis_eval in result.axes:
        if axis_eval.axis in targets:
            axis_eval.target = targets[axis_eval.axis]
            axis_eval.passed = axis_eval.score >= axis_eval.target

    # Recompute aggregate flags
    result.all_passed = all(a.passed for a in result.axes)
    hard_fail_axes = {
        name for name, axis in profile.axes.items() if axis.hard_fail
    }
    result.hard_fail_passed = all(
        a.passed for a in result.axes if a.axis in hard_fail_axes
    )

    return result, record
