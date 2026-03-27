"""Cost tracking models and pricing data.

Pricing is maintained as a Python dict rather than a YAML file.
For Phase 1 we support Anthropic models only. This avoids the maintenance
burden of a static YAML file for 3 models — revisit when provider count grows.

Prices are per 1M tokens as of March 2026.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Pricing per 1M tokens (input, output) in USD
MODEL_PRICING: dict[str, tuple[float, float]] = {
    # Anthropic
    "claude-opus-4-6": (15.00, 75.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (0.80, 4.00),
    # OpenAI (for future use)
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    # Ollama / local (zero cost)
    "ollama/*": (0.0, 0.0),
}


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate cost in USD for a given model and token counts.

    Falls back to zero cost for unrecognised models (assumed local).
    """
    # Check exact match first, then prefix match for ollama
    if model in MODEL_PRICING:
        input_price, output_price = MODEL_PRICING[model]
    elif model.startswith("ollama/"):
        input_price, output_price = 0.0, 0.0
    else:
        # Unknown model — return zero and log a warning upstream
        return 0.0

    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


@dataclass
class CostTracker:
    """Tracks cumulative cost across LLM calls within a refinement run.

    The loop engine checks remaining budget before every LLM call.
    If the estimated cost would exceed the budget, the loop terminates.
    """

    budget_usd: float
    total_usd: float = 0.0
    iteration_usd: float = 0.0
    iteration_budget_usd: float = 0.0
    call_count: int = 0
    _calls: list[dict] = field(default_factory=list)

    def record_call(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        phase: str,
        iteration: int | None = None,
    ) -> float:
        """Record cost of a completed LLM call. Returns the call's cost."""
        cost = estimate_cost(model, input_tokens, output_tokens)
        self.total_usd += cost
        self.iteration_usd += cost
        self.call_count += 1
        self._calls.append({
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost,
            "phase": phase,
            "iteration": iteration,
        })
        return cost

    def start_iteration(self, iteration_budget: float) -> None:
        """Reset per-iteration tracking for a new loop iteration."""
        self.iteration_usd = 0.0
        self.iteration_budget_usd = iteration_budget

    def remaining_budget(self) -> float:
        """How much of the total loop budget remains."""
        return max(0.0, self.budget_usd - self.total_usd)

    def can_afford(self, estimated_cost: float) -> bool:
        """Check if an estimated cost fits within remaining budget."""
        return estimated_cost <= self.remaining_budget()

    def iteration_remaining(self) -> float:
        """How much of the per-iteration budget remains."""
        return max(0.0, self.iteration_budget_usd - self.iteration_usd)
