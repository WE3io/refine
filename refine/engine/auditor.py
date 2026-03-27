"""Convergence detection — the self-audit component.

This is entirely deterministic logic, not an LLM call. It examines the
evaluation trajectory and decides: continue refining, or stop?

The decision algorithm is specified in spec §5.5 and implemented here
as a pure function of the evaluation history, profile config, and cost state.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from refine.models.cost import CostTracker
from refine.models.evaluation import EvaluationResult, ScoredEvaluation
from refine.models.profile import AxisDefinition, LoopConfig, ProfileConfig, QualityTier


class Decision(str, Enum):
    CONTINUE = "CONTINUE"
    STOP = "STOP"


@dataclass(frozen=True)
class AuditVerdict:
    """The auditor's decision: continue or stop, and why."""

    decision: Decision
    reason: str
    detail: str


def compute_aggregate_score(
    evaluation: EvaluationResult,
    axes_config: dict[str, AxisDefinition],
) -> float:
    """Compute weighted mean score, normalised to 0-1 range.

    Formula from spec §5.1:
    For each axis: (score - 1) / 3 * weight
    Then: sum of weighted scores / sum of weights
    """
    weighted_sum = 0.0
    weight_total = 0.0

    for axis_eval in evaluation.axes:
        axis_def = axes_config.get(axis_eval.axis)
        if axis_def is None:
            continue
        normalised = (axis_eval.score - 1) / 3.0
        weighted_sum += normalised * axis_def.weight
        weight_total += axis_def.weight

    if weight_total == 0.0:
        return 0.0

    return weighted_sum / weight_total


def audit(
    evaluation: EvaluationResult,
    iteration: int,
    history: list[ScoredEvaluation],
    profile: ProfileConfig,
    tier: QualityTier,
    cost_tracker: CostTracker,
    estimated_next_cost: float,
) -> AuditVerdict:
    """Determine whether the refinement loop should continue or stop.

    Applies the decision rules from spec §5.5 in strict order:

    1. All axes pass their targets → STOP (quality_threshold_reached)
    2. Hard-fail axis not passed AND budget/iterations remain → CONTINUE
    3. Next iteration estimated cost > remaining budget → STOP (budget_exhausted)
    4. Diminishing returns for `patience` consecutive iterations → STOP
    5. Iteration >= max_iterations → STOP (iteration_cap)
    6. Default → CONTINUE
    """
    max_iterations = profile.get_max_iterations(tier)
    targets = profile.get_tier_targets(tier)
    axes_config = profile.axes

    # Compute current aggregate score
    current_score = compute_aggregate_score(evaluation, axes_config)

    # --- Rule 1: All axes pass ---
    if evaluation.all_passed:
        return AuditVerdict(
            decision=Decision.STOP,
            reason="quality_threshold_reached",
            detail=f"All axes meet targets at iteration {iteration}",
        )

    # --- Rule 2: Hard-fail axis not passed, but resources remain ---
    hard_fail_unmet = []
    for axis_eval in evaluation.axes:
        axis_def = axes_config.get(axis_eval.axis)
        if axis_def and axis_def.hard_fail and not axis_eval.passed:
            hard_fail_unmet.append(axis_eval.axis)

    has_budget = cost_tracker.can_afford(estimated_next_cost)
    has_iterations = iteration < max_iterations

    if hard_fail_unmet and (has_budget and has_iterations):
        return AuditVerdict(
            decision=Decision.CONTINUE,
            reason="hard_fail_unmet",
            detail=(
                f"Hard-fail axes not met: {', '.join(hard_fail_unmet)}. "
                f"Budget and iterations remain."
            ),
        )

    # --- Rule 3: Budget exhausted ---
    if not has_budget:
        return AuditVerdict(
            decision=Decision.STOP,
            reason="budget_exhausted",
            detail=(
                f"Next iteration estimated at ${estimated_next_cost:.2f}, "
                f"remaining budget ${cost_tracker.remaining_budget():.2f}"
            ),
        )

    # --- Rule 4: Diminishing returns ---
    patience = profile.loop.diminishing_returns_patience
    threshold = profile.loop.diminishing_returns_threshold

    if len(history) >= patience:
        recent_deltas = []
        for i in range(len(history) - patience, len(history)):
            if i > 0:
                delta = history[i].aggregate_score - history[i - 1].aggregate_score
            else:
                delta = history[i].aggregate_score  # First iteration: delta from 0
            recent_deltas.append(delta)

        # Check delta between last scored iteration and current
        if history:
            current_delta = current_score - history[-1].aggregate_score
            recent_deltas.append(current_delta)
            # Only check the most recent `patience` deltas
            check_deltas = recent_deltas[-patience:]
        else:
            check_deltas = recent_deltas

        all_below = all(d < threshold for d in check_deltas)

        if all_below and not hard_fail_unmet:
            return AuditVerdict(
                decision=Decision.STOP,
                reason="diminishing_returns",
                detail=(
                    f"Improvement below {threshold} for {patience} consecutive "
                    f"iterations. Recent deltas: {[f'{d:.3f}' for d in check_deltas]}"
                ),
            )

    # --- Rule 5: Iteration cap ---
    if not has_iterations:
        return AuditVerdict(
            decision=Decision.STOP,
            reason="iteration_cap",
            detail=f"Reached maximum iterations ({max_iterations})",
        )

    # --- Rule 6: Default → CONTINUE ---
    # Identify the lowest-scoring axis for targeted refinement
    lowest_axis = min(
        evaluation.axes,
        key=lambda a: (a.score / (targets.get(a.axis, 3) or 3)),
    )
    return AuditVerdict(
        decision=Decision.CONTINUE,
        reason="refinement_needed",
        detail=f"Lowest relative score: {lowest_axis.axis} ({lowest_axis.score}/{targets.get(lowest_axis.axis, '?')})",
    )
