"""Tests for cost tracking and pricing."""

from __future__ import annotations

import pytest

from refine.models.cost import CostTracker, estimate_cost


class TestEstimateCost:
    def test_known_model(self):
        # claude-sonnet-4-6: $3.00 input, $15.00 output per 1M tokens
        cost = estimate_cost("claude-sonnet-4-6", 1000, 500)
        expected = (1000 * 3.0 + 500 * 15.0) / 1_000_000
        assert cost == pytest.approx(expected)

    def test_haiku_model(self):
        # claude-haiku-4-5: $0.80 input, $4.00 output per 1M tokens
        cost = estimate_cost("claude-haiku-4-5", 2000, 1000)
        expected = (2000 * 0.80 + 1000 * 4.00) / 1_000_000
        assert cost == pytest.approx(expected)

    def test_ollama_model_free(self):
        cost = estimate_cost("ollama/llama3", 10000, 5000)
        assert cost == 0.0

    def test_unknown_model_returns_zero(self):
        cost = estimate_cost("some-unknown-model", 1000, 500)
        assert cost == 0.0

    def test_zero_tokens(self):
        cost = estimate_cost("claude-sonnet-4-6", 0, 0)
        assert cost == 0.0


class TestCostTracker:
    def test_initial_state(self):
        ct = CostTracker(budget_usd=5.0)
        assert ct.total_usd == 0.0
        assert ct.remaining_budget() == 5.0
        assert ct.call_count == 0

    def test_record_call(self):
        ct = CostTracker(budget_usd=5.0)
        cost = ct.record_call(
            model="claude-sonnet-4-6",
            input_tokens=1000,
            output_tokens=500,
            phase="generation",
            iteration=1,
        )
        assert cost > 0
        assert ct.total_usd == cost
        assert ct.call_count == 1
        assert ct.remaining_budget() == pytest.approx(5.0 - cost)

    def test_can_afford(self):
        ct = CostTracker(budget_usd=1.0)
        assert ct.can_afford(0.5) is True
        assert ct.can_afford(1.5) is False
        ct.total_usd = 0.8
        assert ct.can_afford(0.3) is False
        assert ct.can_afford(0.1) is True

    def test_iteration_tracking(self):
        ct = CostTracker(budget_usd=5.0)
        ct.start_iteration(0.5)
        assert ct.iteration_usd == 0.0
        assert ct.iteration_budget_usd == 0.5

        ct.record_call("claude-haiku-4-5", 1000, 500, "evaluation", 1)
        assert ct.iteration_usd > 0
        assert ct.iteration_remaining() < 0.5

    def test_remaining_budget_never_negative(self):
        ct = CostTracker(budget_usd=0.01)
        ct.total_usd = 1.0
        assert ct.remaining_budget() == 0.0
