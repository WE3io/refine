# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Build & Test Commands

```bash
# Install (editable, with dev dependencies)
pip install -e ".[dev]"

# Run all tests
pytest

# Run a single test file or function
pytest tests/test_auditor.py
pytest tests/test_auditor.py::TestAuditDecision::test_all_pass_stops -v

# Lint and format
ruff check refine/
ruff format refine/

# Quick e2e smoke test (uses claude -p fallback auth inside Claude Code)
refine "List 3 pros and 3 cons of remote work" --tier quick --max-iterations 1
```

## Architecture

Three-phase pipeline orchestrated by `refine/engine/loop.py`:

```
Setup (decompose) → Loop (generate → evaluate → audit) × N → Teardown (synthesise)
```

**Phase 1 — Decomposition** (`decomposer.py`): Single LLM call breaks prompt into sub-tasks using a profile-specific strategy (question_tree, constraint_map, etc.). Produces `DecompositionResult`.

**Phase 2 — Iterative loop**: For each iteration:
- `generator.py`: generates content per sub-task (iteration 1) or refines based on eval feedback (iteration 2+). Refinement style (additive/eliminative/dialectical/stress_test) is profile-defined.
- `evaluator.py`: separate LLM call scores output on profile-defined axes (1–4 scale). Uses a different model from generation for independence.
- `auditor.py`: **deterministic** decision logic (no LLM). Checks axis pass/fail, budget, diminishing returns, iteration cap. Returns CONTINUE or STOP.

**Phase 3 — Synthesis** (`synthesiser.py`): Final LLM call assembles sub-task outputs into coherent document. Falls back to raw concatenation if synthesis returns empty.

**Context management** (`context.py`): Rolling replacement strategy — each iteration replaces (not appends to) sub-task outputs, keeping context roughly constant. Signals when compaction is needed.

## LLM Abstraction (`refine/engine/llm.py`)

Three auth paths, auto-selected:
1. `ANTHROPIC_API_KEY` → standard PydanticAI Agent
2. `ANTHROPIC_AUTH_TOKEN` → PydanticAI with `AsyncAnthropic(auth_token=...)`
3. No key + `claude` CLI on PATH → shells to `claude -p --output-format json` (automatic inside Claude Code)

Two call functions: `call_llm_structured()` for Pydantic model output (decomposition, evaluation) and `call_llm_text()` for markdown (generation, refinement, synthesis). Both handle retries (3 attempts, exponential backoff) and produce `LLMCallRecord` for the audit trail.

## Profiles

Each profile is a directory under `refine/profiles/` containing `profile.yaml` + 5 Jinja2 templates (decomposition.md, generation.md, evaluation.md, refinement.md, synthesis.md). Profiles define axes, decomposition strategy, refinement style, models, and budget. No engine code changes needed to add a new profile.

Key profile config sections: `axes` (evaluation criteria with weights, targets, hard_fail flags), `loop` (max_iterations, refinement_style, diminishing_returns_threshold), `models` (separate configs for generation/evaluation/synthesis), `budget` (per-iteration and per-loop caps).

Quality tiers (quick/standard/thorough) adjust targets, iteration caps, and budgets from profile base values.

## Planned: `refine research` subcommand

Implementation plan at `docs/pinboard-research-implementation-plan.md`. Adds a Pinboard bookmark discovery and content extraction pipeline as a separate subcommand. New code goes in `refine/research/`. Reuses existing `call_llm_structured`, `call_llm_text`, `CostTracker`, and `Settings`. Minimal changes to existing files (2 lines in cli.py, 1 line in config.py, 3 error classes in errors.py).

## Key Conventions

- **British English** throughout (analyse, colour, honour)
- **Python 3.12+**, async/await for all LLM calls
- **Ruff** for linting (line length 100, rules: E, F, I, N, W, UP, B, SIM, TCH)
- **structlog** for structured logging
- All errors inherit from `RefineError` (`refine/errors.py`)
- Models layer (`refine/models/`) contains only Pydantic schemas — no business logic
- Audit trail: every run writes a JSON trace to `.refine/logs/{run_id}.json`
- Secrets go in `.env` (gitignored), template in `.env.example`
- Generated output goes in `output/` (gitignored)
