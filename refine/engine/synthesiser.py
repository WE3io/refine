"""Synthesis phase — final assembly (teardown).

After the loop terminates, a final LLM call assembles the refined
components into a coherent output with confidence metadata.
"""

from __future__ import annotations

from jinja2 import Environment

import structlog

from refine.engine.llm import call_llm_text
from refine.engine.templates import render_template
from refine.models.cost import CostTracker
from refine.models.decomposition import DecompositionResult
from refine.models.evaluation import EvaluationResult
from refine.models.profile import ProfileConfig
from refine.models.trace import LLMCallRecord

logger = structlog.get_logger()


async def synthesise(
    prompt: str,
    decomposition: DecompositionResult,
    sub_task_outputs: dict[str, str],
    final_evaluation: EvaluationResult,
    profile: ProfileConfig,
    template_env: Environment,
    cost_tracker: CostTracker,
) -> tuple[str, LLMCallRecord]:
    """Assemble refined sub-task outputs into a coherent final document."""
    # Format sub-task outputs
    outputs_text = ""
    for sub_task in decomposition.sub_tasks:
        output = sub_task_outputs.get(sub_task.id, "(no output)")
        outputs_text += f"## {sub_task.title}\n\n{output}\n\n"

    # Format final evaluation summary
    eval_summary_parts = []
    for axis_eval in final_evaluation.axes:
        status = "PASSED" if axis_eval.passed else "NEEDS IMPROVEMENT"
        eval_summary_parts.append(
            f"- {axis_eval.axis}: {axis_eval.score}/{axis_eval.target} ({status})"
        )
    eval_summary = "\n".join(eval_summary_parts)

    rendered = render_template(
        template_env,
        "synthesis.md",
        profile.name,
        prompt=prompt,
        decomposition_summary=decomposition.summary,
        sub_task_outputs=outputs_text,
        final_evaluation=eval_summary,
    )

    logger.debug(
        "synthesis_prompt_assembled",
        sub_task_count=len(decomposition.sub_tasks),
        outputs_text_chars=len(outputs_text),
        eval_summary_chars=len(eval_summary),
        rendered_prompt_chars=len(rendered),
        sub_task_output_lengths={
            st.id: len(sub_task_outputs.get(st.id, ""))
            for st in decomposition.sub_tasks
        },
        rendered_first_300=rendered[:300],
        rendered_last_300=rendered[-300:],
    )

    return await call_llm_text(
        prompt=rendered,
        model_config=profile.models.synthesis,
        cost_tracker=cost_tracker,
        phase="synthesis",
    )
