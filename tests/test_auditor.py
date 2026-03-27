"""Tests for the convergence detection / self-audit component.

The auditor is entirely deterministic — no LLM calls. These tests
verify the decision algorithm from spec §5.5 against known inputs.
"""

from __future__ import annotations

import pytest

from refine.engine.auditor import (
    AuditVerdict,
    Decision,
    audit,
    compute_aggregate_score,
)
from refine.models.cost import CostTracker
from refine.models.evaluation import AxisEvaluation, EvaluationResult, ScoredEvaluation
from refine.models.profile import (
    AxisDefinition,
    BudgetConfig,
    DecompositionConfig,
    DecompositionStrategy,
    LoopConfig,
    ModelConfig,
    ModelsConfig,
    ProfileConfig,
    QualityTier,
    RefinementStyle,
)


def _make_axis_def(target: int = 3, weight: float = 1.0, hard_fail: bool = False) -> AxisDefinition:
    return AxisDefinition(
        description="Test axis",
        levels={1: "Bad", 2: "OK", 3: "Good", 4: "Great"},
        target=target,
        weight=weight,
        hard_fail=hard_fail,
    )


def _make_profile(
    axes: dict[str, AxisDefinition] | None = None,
    max_iterations: int = 5,
    patience: int = 2,
    threshold: float = 0.05,
) -> ProfileConfig:
    if axes is None:
        axes = {
            "coverage": _make_axis_def(target=3, weight=1.0),
            "evidence": _make_axis_def(target=3, weight=1.2, hard_fail=True),
            "depth": _make_axis_def(target=2, weight=0.8),
        }
    return ProfileConfig(
        name="test",
        description="Test profile",
        axes=axes,
        decomposition=DecompositionConfig(strategy=DecompositionStrategy.QUESTION_TREE),
        loop=LoopConfig(
            max_iterations=max_iterations,
            diminishing_returns_patience=patience,
            diminishing_returns_threshold=threshold,
            refinement_style=RefinementStyle.ADDITIVE,
        ),
        models=ModelsConfig(
            generation=ModelConfig(provider="anthropic", model="claude-sonnet-4-6"),
            evaluation=ModelConfig(provider="anthropic", model="claude-haiku-4-5", temperature=0.1),
            synthesis=ModelConfig(provider="anthropic", model="claude-sonnet-4-6", temperature=0.3),
        ),
        budget=BudgetConfig(),
    )


def _make_eval(
    scores: dict[str, int],
    targets: dict[str, int] | None = None,
) -> EvaluationResult:
    if targets is None:
        targets = {k: 3 for k in scores}

    axes = []
    for name, score in scores.items():
        target = targets.get(name, 3)
        axes.append(
            AxisEvaluation(
                axis=name,
                score=score,
                target=target,
                passed=score >= target,
                feedback="Test feedback",
                evidence="Test evidence",
            )
        )

    all_passed = all(a.passed for a in axes)
    return EvaluationResult(
        axes=axes,
        all_passed=all_passed,
        hard_fail_passed=True,  # computed externally in real use
        priority_refinement="coverage",
        overall_feedback="Test overall feedback",
    )


class TestComputeAggregateScore:
    def test_all_level_1(self):
        profile = _make_profile()
        eval_result = _make_eval({"coverage": 1, "evidence": 1, "depth": 1})
        score = compute_aggregate_score(eval_result, profile.axes)
        assert score == 0.0

    def test_all_level_4(self):
        profile = _make_profile()
        eval_result = _make_eval({"coverage": 4, "evidence": 4, "depth": 4})
        score = compute_aggregate_score(eval_result, profile.axes)
        assert score == pytest.approx(1.0)

    def test_mixed_scores_with_weights(self):
        profile = _make_profile()
        # coverage: (2-1)/3 * 1.0 = 0.333
        # evidence: (3-1)/3 * 1.2 = 0.800
        # depth: (1-1)/3 * 0.8 = 0.000
        # weighted sum = 1.133, weight total = 3.0
        eval_result = _make_eval({"coverage": 2, "evidence": 3, "depth": 1})
        score = compute_aggregate_score(eval_result, profile.axes)
        expected = (0.333 * 1.0 + 0.667 * 1.2 + 0.0 * 0.8) / (1.0 + 1.2 + 0.8)
        assert score == pytest.approx(expected, abs=0.01)

    def test_empty_axes(self):
        profile = _make_profile()
        eval_result = EvaluationResult(
            axes=[],
            all_passed=True,
            hard_fail_passed=True,
            priority_refinement="none",
            overall_feedback="empty",
        )
        score = compute_aggregate_score(eval_result, profile.axes)
        assert score == 0.0


class TestAuditDecision:
    def test_rule1_all_passed(self):
        """Rule 1: All axes pass → STOP (quality_threshold_reached)."""
        profile = _make_profile()
        targets = {"coverage": 3, "evidence": 3, "depth": 2}
        eval_result = _make_eval(
            {"coverage": 3, "evidence": 3, "depth": 2},
            targets=targets,
        )
        cost = CostTracker(budget_usd=3.0)

        verdict = audit(
            evaluation=eval_result,
            iteration=1,
            history=[],
            profile=profile,
            tier=QualityTier.STANDARD,
            cost_tracker=cost,
            estimated_next_cost=0.5,
        )
        assert verdict.decision == Decision.STOP
        assert verdict.reason == "quality_threshold_reached"

    def test_rule2_hard_fail_unmet_continues(self):
        """Rule 2: Hard-fail unmet, resources remain → CONTINUE."""
        profile = _make_profile()
        targets = {"coverage": 3, "evidence": 3, "depth": 2}
        eval_result = _make_eval(
            {"coverage": 3, "evidence": 2, "depth": 2},
            targets=targets,
        )
        # Manually set hard_fail_passed to False
        eval_result.hard_fail_passed = False
        eval_result.all_passed = False

        cost = CostTracker(budget_usd=3.0)

        verdict = audit(
            evaluation=eval_result,
            iteration=1,
            history=[],
            profile=profile,
            tier=QualityTier.STANDARD,
            cost_tracker=cost,
            estimated_next_cost=0.5,
        )
        assert verdict.decision == Decision.CONTINUE
        assert verdict.reason == "hard_fail_unmet"

    def test_rule3_budget_exhausted(self):
        """Rule 3: Budget exhausted → STOP."""
        profile = _make_profile()
        targets = {"coverage": 3, "evidence": 3, "depth": 2}
        eval_result = _make_eval(
            {"coverage": 2, "evidence": 2, "depth": 1},
            targets=targets,
        )
        eval_result.all_passed = False

        cost = CostTracker(budget_usd=1.0)
        cost.total_usd = 0.90  # Only $0.10 remaining

        verdict = audit(
            evaluation=eval_result,
            iteration=1,
            history=[],
            profile=profile,
            tier=QualityTier.STANDARD,
            cost_tracker=cost,
            estimated_next_cost=0.50,  # More than remaining
        )
        assert verdict.decision == Decision.STOP
        assert verdict.reason == "budget_exhausted"

    def test_rule5_iteration_cap(self):
        """Rule 5: Max iterations reached → STOP."""
        profile = _make_profile(max_iterations=3)
        targets = {"coverage": 3, "evidence": 3, "depth": 2}
        eval_result = _make_eval(
            {"coverage": 2, "evidence": 2, "depth": 2},
            targets=targets,
        )
        eval_result.all_passed = False

        cost = CostTracker(budget_usd=10.0)

        # Build history with 2 prior iterations
        history = [
            ScoredEvaluation(iteration=1, result=eval_result, aggregate_score=0.3, cost_usd=0.5),
            ScoredEvaluation(iteration=2, result=eval_result, aggregate_score=0.35, cost_usd=1.0),
        ]

        verdict = audit(
            evaluation=eval_result,
            iteration=3,  # At max
            history=history,
            profile=profile,
            tier=QualityTier.STANDARD,
            cost_tracker=cost,
            estimated_next_cost=0.5,
        )
        assert verdict.decision == Decision.STOP
        assert verdict.reason == "iteration_cap"

    def test_rule6_default_continue(self):
        """Rule 6: Default → CONTINUE when nothing else triggers.

        Hard-fail axis (evidence) must pass so rule 2 doesn't trigger.
        Other axes must not all pass so rule 1 doesn't trigger.
        """
        profile = _make_profile(max_iterations=5)
        targets = {"coverage": 3, "evidence": 3, "depth": 2}
        eval_result = _make_eval(
            {"coverage": 2, "evidence": 3, "depth": 2},  # evidence passes (hard-fail), coverage doesn't
            targets=targets,
        )
        eval_result.all_passed = False

        cost = CostTracker(budget_usd=10.0)

        verdict = audit(
            evaluation=eval_result,
            iteration=1,
            history=[],
            profile=profile,
            tier=QualityTier.STANDARD,
            cost_tracker=cost,
            estimated_next_cost=0.5,
        )
        assert verdict.decision == Decision.CONTINUE
        assert verdict.reason == "refinement_needed"


class TestTierTargetAdjustment:
    def test_quick_reduces_targets(self):
        profile = _make_profile()
        targets = profile.get_tier_targets(QualityTier.QUICK)
        # coverage target 3 → 2, evidence target 3 → 2, depth target 2 → 2 (floor)
        assert targets["coverage"] == 2
        assert targets["evidence"] == 2
        assert targets["depth"] == 2  # min_target_floor = 2

    def test_thorough_raises_targets(self):
        profile = _make_profile()
        targets = profile.get_tier_targets(QualityTier.THOROUGH)
        assert targets["coverage"] == 4
        assert targets["evidence"] == 4
        assert targets["depth"] == 3

    def test_standard_uses_default(self):
        profile = _make_profile()
        targets = profile.get_tier_targets(QualityTier.STANDARD)
        assert targets["coverage"] == 3
        assert targets["evidence"] == 3
        assert targets["depth"] == 2

    def test_quick_max_iterations(self):
        profile = _make_profile(max_iterations=5)
        assert profile.get_max_iterations(QualityTier.QUICK) == 2

    def test_thorough_max_iterations(self):
        profile = _make_profile(max_iterations=5)
        assert profile.get_max_iterations(QualityTier.THOROUGH) == 8  # ceil(5*1.5)
