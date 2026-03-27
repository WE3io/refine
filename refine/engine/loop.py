"""Core refinement loop engine.

Orchestrates the three-phase execution flow:
  Setup (decompose) → Iterative Loop (generate → evaluate → audit) × N → Teardown (synthesise)

This is the central module. It coordinates all other engine components
and produces the final output + audit trail.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import structlog
from jinja2 import Environment

from refine.engine.auditor import Decision, audit, compute_aggregate_score
from refine.engine.context import ContextManager, estimate_tokens
from refine.engine.decomposer import decompose
from refine.engine.evaluator import evaluate
from refine.engine.generator import generate_sub_task, refine_sub_task
from refine.engine.synthesiser import synthesise
from refine.engine.templates import create_template_env
from refine.errors import BudgetExhaustedError, InputTooLargeError
from refine.config import INPUT_SIZE_THRESHOLD, get_settings
from refine.models.cost import CostTracker, estimate_cost
from refine.models.decomposition import DecompositionResult
from refine.models.evaluation import EvaluationResult, ScoredEvaluation
from refine.models.profile import ProfileConfig, QualityTier
from refine.models.trace import (
    IterationRecord,
    LLMCallRecord,
    RunTrace,
    TerminationReason,
)

logger = structlog.get_logger()


class LoopResult:
    """Complete result of a refinement loop run."""

    def __init__(self) -> None:
        self.output: str = ""
        self.trace: RunTrace | None = None
        self.decomposition: DecompositionResult | None = None
        self.final_evaluation: EvaluationResult | None = None
        self.iterations_completed: int = 0
        self.termination_reason: str = ""


class ProgressCallback:
    """Interface for the CLI to receive progress updates.

    The loop engine calls these methods at key points. The CLI
    implements this to update the Rich progress display.
    """

    def on_decomposition_complete(self, sub_task_count: int) -> None:
        pass

    def on_iteration_start(self, iteration: int, max_iterations: int) -> None:
        pass

    def on_generation_complete(self, iteration: int, duration_s: float) -> None:
        pass

    def on_evaluation_complete(
        self, iteration: int, evaluation: EvaluationResult, duration_s: float
    ) -> None:
        pass

    def on_verdict(
        self, iteration: int, decision: str, reason: str, cost_usd: float, budget_usd: float
    ) -> None:
        pass

    def on_budget_exceeded(
        self, spent_usd: float, budget_usd: float, estimated_next_usd: float
    ) -> bool:
        """Called when the budget would be exceeded by the next operation.

        Returns True to continue over budget, False to stop.
        Default: stop (safe behaviour for non-interactive contexts).
        """
        return False

    def on_synthesis_start(self) -> None:
        pass

    def on_complete(
        self, iterations: int, cost_usd: float, duration_s: float, reason: str
    ) -> None:
        pass


async def run_loop(
    prompt: str,
    file_content: str,
    profile: ProfileConfig,
    profile_dir: Path,
    tier: QualityTier,
    budget_override: float | None = None,
    max_iterations_override: int | None = None,
    force: bool = False,
    progress: ProgressCallback | None = None,
) -> LoopResult:
    """Execute the complete refinement loop.

    This is the main entry point for the engine. It runs:
    1. Pre-flight checks (input size, budget)
    2. Setup: decomposition
    3. Iterative loop: generate → evaluate → audit
    4. Teardown: synthesis
    5. Produce output + audit trail
    """
    if progress is None:
        progress = ProgressCallback()

    run_id = uuid.uuid4().hex[:12]
    started_at = datetime.now(UTC)
    result = LoopResult()

    # --- Configuration ---
    max_iterations = max_iterations_override or profile.get_max_iterations(tier)
    budget = budget_override or profile.get_budget(tier)
    targets = profile.get_tier_targets(tier)

    cost_tracker = CostTracker(budget_usd=budget)
    template_env = create_template_env(profile_dir)
    context_mgr = ContextManager(model=profile.models.generation.model)

    # Initialise trace
    trace = RunTrace(
        run_id=run_id,
        started_at=started_at,
        profile=profile.name,
        tier=tier.value,
        prompt=prompt,
        file_input=file_content[:200] + "..." if file_content and len(file_content) > 200 else file_content,
        axes_targets=targets,
    )

    logger.info(
        "loop_start",
        run_id=run_id,
        profile=profile.name,
        tier=tier.value,
        max_iterations=max_iterations,
        budget_usd=budget,
    )

    # --- Pre-flight: input size check ---
    if not force:
        input_tokens = estimate_tokens(prompt + (file_content or ""))
        gen_model = profile.models.generation.model
        from refine.engine.context import get_context_limit

        context_limit = get_context_limit(gen_model)
        if input_tokens > context_limit * INPUT_SIZE_THRESHOLD:
            raise InputTooLargeError(input_tokens, context_limit, INPUT_SIZE_THRESHOLD)

    # === PHASE 1: SETUP — DECOMPOSITION ===
    decomp_result, decomp_record = await decompose(
        prompt=prompt,
        file_content=file_content or "",
        profile=profile,
        template_env=template_env,
        cost_tracker=cost_tracker,
    )
    trace.decomposition_call = decomp_record
    result.decomposition = decomp_result
    progress.on_decomposition_complete(len(decomp_result.sub_tasks))

    # Set fixed context
    decomp_summary = (
        f"{decomp_result.summary}\n\nSub-tasks:\n"
        + "\n".join(
            f"- {st.id}: {st.title}" for st in decomp_result.sub_tasks
        )
    )
    context_mgr.set_fixed_context(prompt, file_content or "", decomp_summary)

    # === PHASE 2: ITERATIVE LOOP ===
    evaluation_history: list[ScoredEvaluation] = []
    latest_evaluation: EvaluationResult | None = None

    for iteration in range(1, max_iterations + 1):
        progress.on_iteration_start(iteration, max_iterations)
        iteration_calls: list[LLMCallRecord] = []
        cost_tracker.start_iteration(profile.budget.max_per_iteration_usd)

        import time as _time

        iter_start = _time.monotonic()

        # --- GENERATE or REFINE ---
        gen_start = _time.monotonic()
        for sub_task in decomp_result.sub_tasks:
            # Budget pre-check before each sub-task call
            est_cost = estimate_cost(
                profile.models.generation.model,
                estimate_tokens(prompt) + 500,  # rough input estimate
                profile.models.generation.max_tokens,
            )
            if not cost_tracker.can_afford(est_cost):
                user_continue = progress.on_budget_exceeded(
                    spent_usd=cost_tracker.total_usd,
                    budget_usd=budget,
                    estimated_next_usd=est_cost,
                )
                if user_continue:
                    # Lift the budget ceiling so the loop can proceed
                    cost_tracker.budget_usd = cost_tracker.total_usd + est_cost * 2
                    logger.info("budget_override_accepted", new_budget=cost_tracker.budget_usd)
                else:
                    raise BudgetExhaustedError(
                        cost_tracker.total_usd, budget, iteration
                    )

            if iteration == 1:
                # Initial generation
                output, record = await generate_sub_task(
                    sub_task=sub_task,
                    prompt=prompt,
                    file_content=file_content or "",
                    decomposition=decomp_result,
                    model_config=profile.models.generation,
                    template_env=template_env,
                    profile=profile,
                    cost_tracker=cost_tracker,
                    iteration=iteration,
                )
            else:
                # Targeted refinement
                current = context_mgr.get_sub_task_outputs().get(sub_task.id, "")
                output, record = await refine_sub_task(
                    sub_task=sub_task,
                    current_output=current,
                    prompt=prompt,
                    file_content=file_content or "",
                    decomposition=decomp_result,
                    evaluation=latest_evaluation,
                    model_config=profile.models.generation,
                    template_env=template_env,
                    profile=profile,
                    cost_tracker=cost_tracker,
                    iteration=iteration,
                )

            context_mgr.update_sub_task_output(sub_task.id, output)
            iteration_calls.append(record)

        gen_duration = _time.monotonic() - gen_start
        progress.on_generation_complete(iteration, gen_duration)

        # --- EVALUATE ---
        eval_start = _time.monotonic()
        current_output = context_mgr.get_current_output()

        eval_result, eval_record = await evaluate(
            current_output=current_output,
            prompt=prompt,
            decomposition_summary=decomp_summary,
            profile=profile,
            tier=tier,
            template_env=template_env,
            cost_tracker=cost_tracker,
            iteration=iteration,
        )
        iteration_calls.append(eval_record)
        latest_evaluation = eval_result
        result.final_evaluation = eval_result
        context_mgr.update_evaluation(eval_result.overall_feedback)

        eval_duration = _time.monotonic() - eval_start
        progress.on_evaluation_complete(iteration, eval_result, eval_duration)

        # --- AUDIT (deterministic) ---
        agg_score = compute_aggregate_score(eval_result, profile.axes)

        # Estimate cost of next iteration for budget check
        est_next_cost = cost_tracker.iteration_usd * 1.1  # 10% buffer

        # Compute improvement delta
        prev_score = evaluation_history[-1].aggregate_score if evaluation_history else 0.0
        improvement_delta = agg_score - prev_score

        scored = ScoredEvaluation(
            iteration=iteration,
            result=eval_result,
            aggregate_score=agg_score,
            cost_usd=cost_tracker.total_usd,
        )
        evaluation_history.append(scored)

        verdict = audit(
            evaluation=eval_result,
            iteration=iteration,
            history=evaluation_history[:-1],  # history before this iteration
            profile=profile,
            tier=tier,
            cost_tracker=cost_tracker,
            estimated_next_cost=est_next_cost,
        )

        # Record iteration
        iter_record = IterationRecord(
            iteration=iteration,
            evaluation=eval_result,
            aggregate_score=agg_score,
            improvement_delta=improvement_delta if iteration > 1 else None,
            decision=verdict.decision.value,
            decision_reason=verdict.reason,
            llm_calls=iteration_calls,
            cumulative_cost_usd=cost_tracker.total_usd,
        )
        trace.iterations.append(iter_record)

        progress.on_verdict(
            iteration, verdict.decision.value, verdict.reason,
            cost_tracker.total_usd, budget,
        )

        result.iterations_completed = iteration

        if verdict.decision == Decision.STOP:
            # If stopping due to budget, give the user a chance to continue
            if verdict.reason == "budget_exhausted":
                user_continue = progress.on_budget_exceeded(
                    spent_usd=cost_tracker.total_usd,
                    budget_usd=budget,
                    estimated_next_usd=est_next_cost,
                )
                if user_continue:
                    cost_tracker.budget_usd = cost_tracker.total_usd + est_next_cost * 2
                    logger.info("budget_override_accepted", new_budget=cost_tracker.budget_usd)
                    continue  # skip the break, proceed to next iteration

            trace.termination_reason = TerminationReason(verdict.reason)
            break

        # Check context size before next iteration
        if context_mgr.needs_compaction():
            logger.warning("context_compaction_needed", iteration=iteration)
            context_mgr.prioritised_truncation(
                int(context_mgr.context_limit * 0.7)
            )

    # === PHASE 3: TEARDOWN — SYNTHESIS ===
    progress.on_synthesis_start()

    try:
        synthesis_output, synthesis_record = await synthesise(
            prompt=prompt,
            decomposition=decomp_result,
            sub_task_outputs=context_mgr.get_sub_task_outputs(),
            final_evaluation=latest_evaluation,
            profile=profile,
            template_env=template_env,
            cost_tracker=cost_tracker,
        )
        trace.synthesis_call = synthesis_record
    except Exception as synth_err:
        logger.error("synthesis_failed", error=str(synth_err))
        synthesis_output = ""

    # Fallback: if synthesis returned empty, assemble raw sub-task outputs
    if not synthesis_output.strip():
        logger.warning(
            "synthesis_empty_fallback",
            msg="Synthesis returned empty output — using raw sub-task outputs",
        )
        parts = []
        for sub_task in decomp_result.sub_tasks:
            output = context_mgr.get_sub_task_outputs().get(sub_task.id, "")
            if output.strip():
                parts.append(f"## {sub_task.title}\n\n{output}")
        synthesis_output = "\n\n---\n\n".join(parts)

    # === FINALISE ===
    completed_at = datetime.now(UTC)
    trace.completed_at = completed_at
    trace.total_cost_usd = cost_tracker.total_usd
    trace.total_duration_seconds = (completed_at - started_at).total_seconds()
    if trace.termination_reason is None:
        trace.termination_reason = TerminationReason.QUALITY_THRESHOLD_REACHED
    trace.axes_final = {
        a.axis: a.score for a in latest_evaluation.axes
    } if latest_evaluation else None

    result.output = synthesis_output
    result.trace = trace
    result.termination_reason = trace.termination_reason.value

    total_duration = trace.total_duration_seconds
    progress.on_complete(
        result.iterations_completed,
        cost_tracker.total_usd,
        total_duration,
        result.termination_reason,
    )

    logger.info(
        "loop_complete",
        run_id=run_id,
        iterations=result.iterations_completed,
        termination=result.termination_reason,
        cost_usd=f"{cost_tracker.total_usd:.2f}",
        duration_s=f"{total_duration:.1f}",
    )

    return result


def format_output_metadata(trace: RunTrace) -> str:
    """Format the metadata block appended to the output as an HTML comment."""
    axes_lines = []
    if trace.axes_final and trace.axes_targets:
        for axis, score in trace.axes_final.items():
            target = trace.axes_targets.get(axis, "?")
            status = "✓" if score >= (target if isinstance(target, int) else 0) else "✗"
            axes_lines.append(f"  {axis}: {score}/{target} {status}")

    return (
        f"<!-- refine-metadata\n"
        f"profile: {trace.profile}\n"
        f"tier: {trace.tier}\n"
        f"iterations: {len(trace.iterations)}\n"
        f"termination: {trace.termination_reason.value if trace.termination_reason else 'unknown'}\n"
        f"cost_usd: {trace.total_cost_usd:.2f}\n"
        f"duration_seconds: {trace.total_duration_seconds:.1f}\n"
        f"axes:\n" + "\n".join(axes_lines) + "\n"
        f"log: .refine/logs/{trace.run_id}.json\n"
        f"-->"
    )


def save_trace(trace: RunTrace, log_dir: Path) -> Path:
    """Save the run trace as a structured JSON file."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{trace.run_id}.json"
    log_path.write_text(trace.model_dump_json(indent=2))
    return log_path
