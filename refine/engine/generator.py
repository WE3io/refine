"""Generation and refinement phase.

Handles both initial generation (iteration 1) and targeted refinement
(subsequent iterations). The context passed to refinement depends on
the refinement style defined in the profile (spec §5.3).
"""

from __future__ import annotations

import structlog
from jinja2 import Environment

logger = structlog.get_logger()

from refine.engine.llm import call_llm_text
from refine.engine.templates import render_template
from refine.models.cost import CostTracker
from refine.models.decomposition import DecompositionResult, SubTask
from refine.models.evaluation import EvaluationResult
from refine.models.profile import ModelConfig, ProfileConfig, RefinementStyle
from refine.models.trace import LLMCallRecord


async def generate_sub_task(
    sub_task: SubTask,
    prompt: str,
    file_content: str,
    decomposition: DecompositionResult,
    model_config: ModelConfig,
    template_env: Environment,
    profile: ProfileConfig,
    cost_tracker: CostTracker,
    iteration: int,
) -> tuple[str, LLMCallRecord]:
    """Generate initial content for a single sub-task (iteration 1)."""
    sub_tasks_summary = "\n".join(
        f"- {st.id}: {st.title} — {st.description}" for st in decomposition.sub_tasks
    )

    rendered = render_template(
        template_env,
        "generation.md",
        profile.name,
        prompt=prompt,
        file_content=file_content or "(no file input provided)",
        decomposition_summary=decomposition.summary,
        sub_tasks=sub_tasks_summary,
        current_sub_task=f"**{sub_task.title}**: {sub_task.description}",
    )

    logger.debug(
        "generation_prompt_assembled",
        sub_task_id=sub_task.id,
        rendered_prompt_chars=len(rendered),
    )

    return await call_llm_text(
        prompt=rendered,
        model_config=model_config,
        cost_tracker=cost_tracker,
        phase="generation",
        iteration=iteration,
    )


async def refine_sub_task(
    sub_task: SubTask,
    current_output: str,
    prompt: str,
    file_content: str,
    decomposition: DecompositionResult,
    evaluation: EvaluationResult,
    model_config: ModelConfig,
    template_env: Environment,
    profile: ProfileConfig,
    cost_tracker: CostTracker,
    iteration: int,
    eliminated_candidates: str = "",
    assumption_to_challenge: str = "",
) -> tuple[str, LLMCallRecord]:
    """Refine a sub-task based on evaluation feedback.

    The context passed depends on the refinement style (spec §5.3):

    - Additive: prompt + decomposition + previous output + evaluation feedback
    - Eliminative: + eliminated candidates
    - Dialectical: prompt + decomposition + evaluation feedback only (NOT previous output)
    - Stress-test: + specific assumption to challenge
    """
    style = profile.loop.refinement_style
    sub_tasks_summary = "\n".join(
        f"- {st.id}: {st.title} — {st.description}" for st in decomposition.sub_tasks
    )

    # For dialectical style, we deliberately omit the previous output
    # to prevent anchoring on the previous position
    if style == RefinementStyle.DIALECTICAL:
        output_context = "(Previous output intentionally withheld to prevent anchoring)"
    else:
        output_context = current_output

    rendered = render_template(
        template_env,
        "refinement.md",
        profile.name,
        prompt=prompt,
        file_content=file_content or "(no file input provided)",
        decomposition_summary=decomposition.summary,
        sub_tasks=sub_tasks_summary,
        current_sub_task=f"**{sub_task.title}**: {sub_task.description}",
        current_output=output_context,
        evaluation_feedback=evaluation.overall_feedback,
        priority_refinement=evaluation.priority_refinement,
        refinement_style=style.value,
        eliminated_candidates=eliminated_candidates or "(none)",
        assumption_to_challenge=assumption_to_challenge or "(none specified)",
    )

    return await call_llm_text(
        prompt=rendered,
        model_config=model_config,
        cost_tracker=cost_tracker,
        phase="refinement",
        iteration=iteration,
    )
