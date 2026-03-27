"""Task decomposition — the setup phase.

Analyses the input prompt (and any supplied context material) and breaks
it into sub-questions or sub-tasks. This is a single LLM call that
determines the structure of all subsequent generation and evaluation.
"""

from __future__ import annotations

from jinja2 import Environment

from refine.engine.llm import call_llm_structured
from refine.engine.templates import render_template
from refine.models.cost import CostTracker
from refine.models.decomposition import DecompositionResult
from refine.models.profile import ProfileConfig
from refine.models.trace import LLMCallRecord


async def decompose(
    prompt: str,
    file_content: str,
    profile: ProfileConfig,
    template_env: Environment,
    cost_tracker: CostTracker,
) -> tuple[DecompositionResult, LLMCallRecord]:
    """Run the decomposition phase.

    Produces a structured DecompositionResult listing sub-tasks
    with their scope and dependencies.
    """
    rendered_prompt = render_template(
        template_env,
        "decomposition.md",
        profile.name,
        prompt=prompt,
        file_content=file_content or "(no file input provided)",
        max_sub_tasks=str(profile.decomposition.max_sub_tasks),
        strategy=profile.decomposition.strategy.value,
    )

    # Use the generation model for decomposition (it's a creative task)
    result, record = await call_llm_structured(
        prompt=rendered_prompt,
        output_type=DecompositionResult,
        model_config=profile.models.generation,
        cost_tracker=cost_tracker,
        phase="decomposition",
    )

    return result, record
