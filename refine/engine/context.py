"""Context window management with rolling summary strategy.

The key insight: each refinement iteration replaces (not appends to) the
working output. Previous iterations are logged but not passed to the model.
This keeps context size roughly constant regardless of iteration count.

Token estimation uses tiktoken (cl100k_base) as a reasonable proxy for
Anthropic models. Exact counts come from API response metadata after calls.
"""

from __future__ import annotations

import tiktoken

from refine.config import CONTEXT_COMPACTION_THRESHOLD, MODEL_CONTEXT_LIMITS
from refine.errors import ContextOverflowError

# Use cl100k_base as a reasonable cross-model token estimator
_ENCODER = tiktoken.get_encoding("cl100k_base")


def estimate_tokens(text: str) -> int:
    """Estimate token count for a text string."""
    return len(_ENCODER.encode(text))


def get_context_limit(model: str) -> int:
    """Get the context window size for a model.

    Returns a conservative default for unknown models.
    """
    return MODEL_CONTEXT_LIMITS.get(model, 100_000)


class ContextManager:
    """Manages accumulated context across refinement iterations.

    Implements the rolling summary strategy from spec §6.1:
    - current_output: latest version of each sub-task response (replaces previous)
    - evaluation_summary: only the most recent evaluation
    - cumulative context = original prompt + decomposition + current_output + latest eval

    This class does NOT perform summarisation itself — it tracks sizes and
    signals when compaction is needed. The loop engine handles the actual
    summarisation LLM call.
    """

    def __init__(self, model: str) -> None:
        self.model = model
        self.context_limit = get_context_limit(model)
        self.compaction_threshold = int(self.context_limit * CONTEXT_COMPACTION_THRESHOLD)

        # Fixed context (set once, doesn't change across iterations)
        self._prompt: str = ""
        self._file_content: str = ""
        self._decomposition: str = ""

        # Rolling context (replaced each iteration)
        self._sub_task_outputs: dict[str, str] = {}
        self._latest_evaluation: str = ""

    def set_fixed_context(
        self, prompt: str, file_content: str, decomposition: str
    ) -> None:
        """Set the fixed portion of context (called once during setup)."""
        self._prompt = prompt
        self._file_content = file_content
        self._decomposition = decomposition

    def update_sub_task_output(self, sub_task_id: str, output: str) -> None:
        """Replace (not append) the output for a sub-task."""
        self._sub_task_outputs[sub_task_id] = output

    def update_evaluation(self, evaluation_text: str) -> None:
        """Replace the evaluation context with the latest result."""
        self._latest_evaluation = evaluation_text

    def get_current_output(self) -> str:
        """Get the combined current output across all sub-tasks."""
        parts = []
        for task_id, output in sorted(self._sub_task_outputs.items()):
            parts.append(f"## {task_id}\n\n{output}")
        return "\n\n".join(parts)

    def estimate_current_tokens(self) -> int:
        """Estimate total tokens of the current cumulative context."""
        full_context = self._build_full_context()
        return estimate_tokens(full_context)

    def needs_compaction(self) -> bool:
        """Check if current context exceeds the compaction threshold."""
        return self.estimate_current_tokens() > self.compaction_threshold

    def check_fits(self, additional_text: str = "") -> None:
        """Raise ContextOverflowError if context won't fit in the model's window.

        Call this before constructing an LLM prompt. Pass any additional text
        (like system prompt or template overhead) that will be added.
        """
        total = self.estimate_current_tokens() + estimate_tokens(additional_text)
        if total > self.context_limit:
            raise ContextOverflowError(total, self.context_limit, self.model)

    def get_sub_task_outputs(self) -> dict[str, str]:
        """Get all current sub-task outputs."""
        return dict(self._sub_task_outputs)

    def get_fixed_prompt(self) -> str:
        return self._prompt

    def get_file_content(self) -> str:
        return self._file_content

    def get_decomposition(self) -> str:
        return self._decomposition

    def get_latest_evaluation(self) -> str:
        return self._latest_evaluation

    def _build_full_context(self) -> str:
        """Build the complete context string for token estimation."""
        parts = [self._prompt]
        if self._file_content:
            parts.append(self._file_content)
        if self._decomposition:
            parts.append(self._decomposition)
        current_output = self.get_current_output()
        if current_output:
            parts.append(current_output)
        if self._latest_evaluation:
            parts.append(self._latest_evaluation)
        return "\n\n".join(parts)

    def prioritised_truncation(self, target_tokens: int) -> None:
        """Truncate sub-task outputs to fit within target token count.

        Strategy from spec §6.2: truncate the outputs with the highest
        evaluation scores first (they need the least refinement).
        For Phase 1, we use a simpler strategy: truncate the longest outputs
        first, as we don't have per-sub-task scores easily accessible here.
        """
        while self.estimate_current_tokens() > target_tokens and self._sub_task_outputs:
            # Find the longest sub-task output
            longest_id = max(
                self._sub_task_outputs,
                key=lambda k: len(self._sub_task_outputs[k]),
            )
            current = self._sub_task_outputs[longest_id]
            # Truncate to half its current length
            half = len(current) // 2
            if half < 100:
                # Too short to truncate meaningfully — remove entirely
                self._sub_task_outputs[longest_id] = "[Truncated for context limits]"
            else:
                self._sub_task_outputs[longest_id] = (
                    current[:half] + "\n\n[... truncated for context limits ...]"
                )
