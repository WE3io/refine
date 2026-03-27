# Refinement Loop Orchestrator — Design Specification

**Version:** 0.2
**Date:** 2026-03-26
**Author:** Sunil (with Claude)
**Status:** Design phase — pre-implementation

---

## 1. Overview

### 1.1 What This Is

A CLI tool that wraps LLM API calls in iterative refinement loops to produce higher-quality outputs for complex cognitive tasks. Rather than relying on a single prompt-and-response cycle, the orchestrator decomposes a task, generates an initial response, evaluates it against task-specific quality criteria, and refines it through targeted iteration — stopping when quality thresholds are met or the cost budget is exhausted.

### 1.2 Design Lineage

This system draws on three bodies of research:

**Poetiq's meta-system architecture** — specifically the refinement loop pattern (generate → evaluate → refine → repeat), self-auditing for convergence detection, the principle that "the prompt is an interface, not the intelligence" (orchestration determines *what* to ask), and Pareto-aware cost control. Poetiq demonstrated these principles on abstract reasoning benchmarks; this system generalises them to open-ended cognitive tasks.

**Pinboard research collection** (20 sources processed) — which identified converging patterns across micro-agent, Claude Code, prompt engineering literature, and engineering evaluation frameworks: filesystem-based configuration, multi-provider model abstraction, role-based evaluation personas, multi-axis quality assessment (engineering ladders model), and structured JSON output for programmatic evaluation.

**Structured generation landscape analysis** — which mapped the tooling ecosystem (Instructor, PydanticAI, Outlines, DSPy) and established that PydanticAI provides the optimal foundation for this system, with DSPy's optimiser pipeline as a future upgrade path.

### 1.3 Core Thesis

LLMs contain more knowledge and reasoning capacity than naive single-shot querying reveals. The bottleneck is not model intelligence but orchestration intelligence — knowing what questions to ask, in what order, and how to evaluate whether the answers are good enough. This tool encodes that orchestration intelligence into reusable, task-specific refinement profiles.

### 1.4 What This Is Not

This is not a general-purpose agent framework. It does not manage long-running autonomous workflows, browse the web, or execute code in sandboxes. It is a focused tool for improving the quality of LLM-generated analysis, research, and strategic output through disciplined iteration.

---

## 2. Architecture

### 2.1 System Layers

```
┌─────────────────────────────────────────────┐
│  CLI Interface                              │
│  (prompt/file input, progress, output)      │
├─────────────────────────────────────────────┤
│  Refinement Loop Engine                     │
│  (orchestrates the phases below)            │
├──────────────┬──────────────────────────────┤
│  Setup       │  Iterative Loop              │
│  (decompose) │  (generate → evaluate →      │
│              │   refine → audit) × N        │
│  Teardown    │                              │
│  (synthesise)│                              │
├──────────────┴──────────────────────────────┤
│  Evaluation Layer                           │
│  (multi-axis scoring, feedback generation,  │
│   convergence detection)                    │
├─────────────────────────────────────────────┤
│  Model Abstraction Layer                    │
│  (provider routing, cost tracking,          │
│   structured output enforcement)            │
├─────────────────────────────────────────────┤
│  LLM Providers                              │
│  (Anthropic, OpenAI, Ollama, etc.)          │
└─────────────────────────────────────────────┘
```

### 2.2 Execution Flow

The execution has three distinct phases: setup (runs once), the iterative loop (runs N times), and teardown (runs once).

**Setup: Decomposition** — The system analyses the input prompt (and any supplied context material) and breaks it into sub-questions or sub-tasks. This is itself an LLM call, using a decomposition prompt from the refinement profile. The decomposition determines the structure of the final output and the sequence of generation targets. It produces a structured `DecompositionResult` listing each sub-task with its scope and dependencies.

**Loop Iteration (repeats until termination):**

1. **Generate** — Produce or refine responses for each sub-task. On the first iteration this is initial generation (cheap, fast, higher temperature). On subsequent iterations this is targeted refinement, addressing only the gaps identified by the previous evaluation. The system passes context according to the refinement style (see §4.3).

2. **Evaluate** — A separate LLM call reviews the current output against the profile's evaluation criteria. Uses a different model from generation where possible (see §4.4 on evaluator independence). Produces a structured `EvaluationResult` with per-axis scores and actionable feedback. Uses near-zero temperature for deterministic assessment.

3. **Audit** — The convergence detector examines the evaluation trajectory and decides: continue, or stop? This is deterministic logic (not an LLM call) that compares scores against thresholds, checks the cost budget, and detects diminishing returns. See §4.5 for the decision algorithm.

**Teardown: Synthesis** — After the loop terminates, a final LLM call assembles the refined components into a coherent output with confidence metadata. Sections that required heavy refinement are annotated differently from sections that passed early.

### 2.3 Loop Termination Conditions

The loop exits when any of these conditions is met (checked in order):

1. **Quality threshold reached** — All evaluation axes meet their target level for the selected quality tier.
2. **Cost budget exhausted** — The next iteration's estimated cost would exceed the remaining per-loop budget.
3. **Diminishing returns** — The improvement delta has fallen below threshold for 2 consecutive iterations.
4. **Maximum iterations reached** — A hard cap (configurable per profile, default: 5) prevents runaway loops.

When the loop exits on conditions 2, 3, or 4, the output metadata indicates which axes did not meet target and why the loop stopped.

---

## 3. Input Handling

### 3.1 Prompt Input

The primary input is a natural-language prompt describing the task:

```bash
refine "Analyse the competitive landscape for AI meta-systems" \
  --profile deep-research
```

### 3.2 File Input

For tasks that operate on existing content (refining a draft, analysing a document, stress-testing a strategy), the system accepts file input:

```bash
# Refine an existing document
refine --input draft.md --profile deep-research

# Analyse a strategy document adversarially
refine --input strategy.md --profile adversarial-analysis

# Combine prompt with file context
refine "Evaluate this against current market conditions" \
  --input business-plan.md --profile strategic-planning
```

When file input is provided, the decomposition phase treats the file content as context material alongside the prompt. The system reads the file and includes it in the decomposition call, but does not attempt to reproduce or rewrite the file verbatim — it uses the content to inform the analysis.

### 3.3 Stdin

For pipeline integration:

```bash
cat brief.md | refine --profile solution-engineering
```

### 3.4 Input Size Limits

The system estimates the token count of the combined prompt + file input before starting. If the input alone would consume more than 40% of the model's context window, the system warns the user and suggests either summarising the input or switching to a model with a larger context window. This is a pre-flight check, not a hard block — the user can override with `--force`.

---

## 4. Refinement Profiles

### 4.1 Profile Structure

Refinement profiles are the core configuration objects. Each profile defines how the loop behaves for a specific task type. Profiles are stored as filesystem-based skill directories — one directory per task type, containing markdown and YAML files.

```
profiles/
├── deep-research/
│   ├── profile.yaml          # metadata, axis definitions, thresholds
│   ├── decomposition.md      # prompt template for breaking down the task
│   ├── generation.md         # prompt template for initial generation
│   ├── evaluation.md         # prompt template for evaluation (includes persona)
│   ├── refinement.md         # prompt template for targeted refinement
│   └── synthesis.md          # prompt template for final assembly
├── solution-engineering/
│   └── ...
├── adversarial-analysis/
│   └── ...
└── strategic-planning/
    └── ...
```

Prompt templates use `{{variable}}` interpolation for dynamic values (the user's prompt, sub-task descriptions, previous output, evaluation feedback, etc.). The engine populates these at call time.

### 4.2 Profile YAML Schema

```yaml
name: deep-research
description: "Multi-source research synthesis with evidence grading"
version: 1

# Evaluation axes (inspired by engineering ladders model)
# Each axis has 4 progressive levels (1=poor, 4=excellent)
# Targets define the minimum acceptable level
axes:
  coverage:
    description: "Has the question space been fully explored?"
    levels:
      1: "Major sub-topics missing"
      2: "Core topics covered, gaps in secondary areas"
      3: "Comprehensive coverage, minor gaps only"
      4: "Exhaustive — no significant gaps identifiable"
    target: 3
    weight: 1.0      # relative importance (default 1.0)
    hard_fail: false  # if true, loop cannot exit until this axis passes

  evidence_quality:
    description: "Are claims supported by credible sources?"
    levels:
      1: "Unsupported assertions dominate"
      2: "Some claims supported, many without evidence"
      3: "Most claims supported, sources cited"
      4: "All significant claims evidenced, source quality assessed"
    target: 3
    weight: 1.2       # slightly more important than other axes
    hard_fail: true    # must pass regardless of other scores

  coherence:
    description: "Is the argument internally consistent?"
    levels:
      1: "Contradictions present, logic gaps"
      2: "Mostly consistent, minor contradictions"
      3: "Internally consistent, well-structured"
      4: "Rigorously coherent, contradictions explicitly addressed"
    target: 3
    weight: 1.0
    hard_fail: false

  depth:
    description: "Does the analysis go beyond surface-level?"
    levels:
      1: "Surface-level summary only"
      2: "Some analysis beyond description"
      3: "Substantive analysis with original synthesis"
      4: "Deep analysis revealing non-obvious insights"
    target: 2
    weight: 0.8
    hard_fail: false

  actionability:
    description: "Can the reader act on the findings?"
    levels:
      1: "Purely descriptive, no implications drawn"
      2: "Some implications noted"
      3: "Clear recommendations with rationale"
      4: "Prioritised, context-specific recommendations"
    target: 2
    weight: 0.8
    hard_fail: false

# Decomposition strategy
decomposition:
  strategy: "question_tree"   # question_tree | constraint_map | stakeholder_map | goal_decomposition
  max_sub_tasks: 8

# Loop parameters
loop:
  max_iterations: 5
  diminishing_returns_threshold: 0.05  # minimum weighted improvement to continue
  diminishing_returns_patience: 2      # consecutive below-threshold iterations before stopping
  refinement_style: "additive"         # additive | eliminative | dialectical | stress_test
  min_target_floor: 2                  # no axis target can drop below this (even in Quick tier)

# Model configuration
models:
  generation:
    provider: "anthropic"
    model: "claude-sonnet-4-6"
    temperature: 0.7
    max_tokens: 4096
  evaluation:
    provider: "anthropic"
    model: "claude-haiku-4-5"  # deliberately different from generation model
    temperature: 0.1
    max_tokens: 2048
  synthesis:
    provider: "anthropic"
    model: "claude-sonnet-4-6"
    temperature: 0.3
    max_tokens: 8192

# Cost controls
budget:
  max_per_iteration_usd: 0.50
  max_per_loop_usd: 3.00
  escalation_strategy: "start_cheap"   # start_cheap | fixed | adaptive
```

### 4.3 Quality Tiers

Each profile supports three quality tiers that adjust axis targets and loop parameters:

**Quick** — Reduced targets (all axes -1 from default, but never below `min_target_floor`, default 2). Max 2 iterations. Smaller cost budget. For rapid drafts where speed matters more than polish.

**Standard** — Default targets as defined in profile.yaml. Max iterations as configured (default 5). The normal operating mode.

**Thorough** — Elevated targets (all axes +1 from default, capped at 4). Max iterations increased by 50% (rounded up). Larger cost budget. For high-stakes outputs where quality justifies the spend.

The `min_target_floor` prevents the Quick tier from producing outputs the system itself considers poor. A target of 2 means "acceptable but not thorough" — the system still produces something useful, just with less refinement.

### 4.4 Built-in Profiles

The system ships with four profiles:

**deep-research** — Axes: Coverage, Evidence Quality, Coherence, Depth, Actionability. Decomposition: question tree. Refinement: additive (fill gaps, deepen thin areas, resolve contradictions). Evidence Quality is a hard-fail axis.

**solution-engineering** — Axes: Constraint Satisfaction, Feasibility, Trade-off Clarity, Precedent Analysis, Edge Cases. Decomposition: constraint mapping. Refinement: eliminative (narrow solution space by stress-testing candidates). Constraint Satisfaction is a hard-fail axis.

**adversarial-analysis** — Axes: Steel-man Quality, Logical Rigour, Assumption Surfacing, Perspective Completeness, Synthesis Balance. Decomposition: stakeholder mapping. Refinement: dialectical (alternating perspectives — argue for, then argue against, then synthesise). Steel-man Quality is a hard-fail axis.

**strategic-planning** — Axes: Internal Coherence, Resource Feasibility, Second-order Consequences, Contingency Coverage, Timeline Realism. Decomposition: goal decomposition. Refinement: stress-test (systematically challenge each key assumption). Internal Coherence is a hard-fail axis.

### 4.5 Custom Profiles

Users can create custom profiles by adding a new directory under `profiles/`. The system validates profile completeness at startup:

- All required files present (profile.yaml + 5 prompt templates)
- YAML schema validates (axes have valid levels 1-4, targets within range, weights > 0)
- Prompt templates contain required interpolation variables
- At least one hard-fail axis defined (to prevent the loop from exiting with uniformly poor output)
- Model identifiers are resolvable against available providers

Validation failures produce specific error messages naming the file, field, and problem. The system exits with code 1 — it does not attempt to run with a malformed profile.

---

## 5. Evaluation Architecture

### 5.1 Multi-Axis Evaluation Model

The evaluation layer is the system's core differentiator. Rather than a single quality score or binary pass/fail, every evaluation produces a structured assessment across all axes defined in the active profile.

The evaluation output is a Pydantic model:

```python
from pydantic import BaseModel, Field

class AxisEvaluation(BaseModel):
    axis: str = Field(description="Name of the evaluation axis")
    score: int = Field(ge=1, le=4, description="Current level (1-4)")
    target: int = Field(ge=1, le=4, description="Target level for this tier")
    passed: bool = Field(description="Whether score >= target")
    feedback: str = Field(
        description="Specific, actionable feedback for refinement. "
        "Must identify concrete gaps, not vague suggestions."
    )
    evidence: str = Field(
        description="Direct reference to content in the output "
        "that supports this score (quote or cite specific sections)"
    )

class EvaluationResult(BaseModel):
    axes: list[AxisEvaluation]
    all_passed: bool = Field(description="Whether all axes meet their targets")
    hard_fail_passed: bool = Field(
        description="Whether all hard-fail axes meet their targets"
    )
    priority_refinement: str = Field(
        description="Which axis to prioritise in next iteration and why"
    )
    overall_feedback: str = Field(
        description="Summary assessment: what is strongest, what is weakest, "
        "and what single change would most improve quality"
    )
```

Note: `iteration` and `aggregate_score` are computed by the loop engine, not by the LLM. This keeps the evaluation prompt focused on qualitative assessment rather than asking the model to do arithmetic.

**Aggregate score computation** (performed by engine, not LLM):

```python
def compute_aggregate(axes: list[AxisEvaluation], profile: Profile) -> float:
    """Weighted mean, normalised to 0-1 range."""
    weighted_sum = sum(
        (a.score - 1) / 3 * profile.axes[a.axis].weight
        for a in axes
    )
    weight_total = sum(profile.axes[a.axis].weight for a in axes)
    return weighted_sum / weight_total
```

This normalises each axis to 0-1 (where level 1 = 0.0, level 4 = 1.0) before applying weights. The convergence detector operates on this normalised score.

### 5.2 Evaluation Personas

Each evaluation call uses a role-based persona defined in the profile's `evaluation.md`. The persona frames the evaluator's perspective and priorities:

- Deep research evaluator: "You are a rigorous research auditor. Your job is to identify gaps in coverage, unsupported claims, and internal contradictions. You are not generous — you score based on evidence, not effort."
- Adversarial analysis evaluator: "You are a red-team adversary. Your job is to find the weakest points in each argument, identify hidden assumptions, and determine whether opposing positions have been genuinely steel-manned."

### 5.3 Feedback Architecture

The context passed to the refinement call depends on the refinement style. This is the most important architectural decision for output quality.

**Additive** (deep research) — Pass: original prompt + decomposition + previous output + evaluation feedback. The LLM needs to see what it already produced to avoid regenerating it. It addresses gaps while preserving existing good content.

**Eliminative** (solution engineering) — Pass: original prompt + decomposition + previous output + evaluation feedback + list of eliminated candidates with reasons. The LLM knows what's already been ruled out and why, preventing it from re-proposing discarded options.

**Dialectical** (adversarial analysis) — Pass: original prompt + decomposition + evaluation feedback only (NOT the previous output). This prevents the LLM from anchoring on its previous position. Each iteration generates a fresh perspective informed by the critique of the last one.

**Stress-test** (strategic planning) — Pass: original prompt + decomposition + previous output + evaluation feedback + a specific assumption to challenge (selected by the evaluator's `priority_refinement` field). The LLM is asked to explore "what happens if [assumption] is wrong?" and revise the plan accordingly.

### 5.4 Evaluator Independence

Self-evaluation bias is a known risk: if the same model generates and evaluates, it may rate its own output generously. The system mitigates this through:

1. **Model separation by default.** The profile schema specifies separate models for generation and evaluation. The default configuration uses a different model class for evaluation (e.g., Haiku for evaluation when Sonnet generates). This is a soft default, not a hard requirement — users can override.

2. **Persona-driven calibration.** Evaluation personas are explicitly instructed to be critical, not generous. The `evaluation.md` template includes calibration language: "A score of 3 means genuinely good, not merely adequate. Reserve 4 for output that would satisfy an expert reviewer. When in doubt, score lower."

3. **Evidence requirement.** The `evidence` field in `AxisEvaluation` forces the evaluator to cite specific content supporting each score. This makes inflated scores harder to produce because the model must justify them concretely.

This does not fully solve the problem. A future enhancement (Phase 4) could implement multi-evaluator consensus: two different models evaluate independently, and scores are reconciled. For MVP, the combination of model separation + strict personas + evidence requirements provides adequate mitigation.

### 5.5 Convergence Detection

The self-audit is deterministic logic, not an LLM call. It examines the evaluation trajectory and applies these rules in order:

```
1. IF all axes pass their targets:
     → STOP (reason: quality_threshold_reached)

2. IF any hard-fail axis has not passed AND budget/iterations remain:
     → CONTINUE (hard-fail axes override diminishing returns)

3. IF estimated cost of next iteration > remaining budget:
     → STOP (reason: budget_exhausted)

4. IF improvement_delta < threshold for `patience` consecutive iterations:
     → STOP (reason: diminishing_returns)

5. IF iteration >= max_iterations:
     → STOP (reason: iteration_cap)

6. → CONTINUE (refine the lowest-weighted-score axis)
```

Rule 2 is critical: it prevents the loop from stopping on diminishing returns if a hard-fail axis hasn't been satisfied. This ensures that Evidence Quality (for research) or Constraint Satisfaction (for solutions) is always met before the system declares completion.

**Improvement delta** is computed as the change in weighted aggregate score between consecutive iterations. The `patience` parameter (default 2) requires the delta to be below threshold for multiple consecutive iterations before triggering, preventing premature exit on a single flat iteration.

---

## 6. Context Window Management

This is critical even at MVP. A deep-research task with 6 sub-tasks and 3 iterations generates substantial accumulated context.

### 6.1 Strategy: Rolling Summary

After each iteration, the engine produces a compressed representation of the current state:

- **Current output**: the latest version of each sub-task response (replacing, not appending to, previous versions)
- **Evaluation summary**: only the most recent evaluation scores and feedback (previous evaluations are logged but not passed to the model)
- **Cumulative context**: original prompt + decomposition + current output + latest evaluation

This means the context passed to each refinement call is roughly constant in size regardless of iteration count. Previous iterations are captured in the audit log but do not accumulate in the model's context window.

### 6.2 Pre-flight Token Estimation

Before each LLM call, the engine estimates the total token count of the prompt being constructed. If the estimate exceeds 80% of the model's context window, the engine:

1. Summarises the current output (using a cheap, fast LLM call) before passing it to the next phase.
2. Logs a warning in the audit trail noting the summarisation occurred.
3. If summarisation is insufficient, truncates the oldest sub-task responses (those with the highest evaluation scores, i.e. the ones least in need of refinement).

### 6.3 Model Context Limits

The engine maintains a registry of context window sizes per model. This is checked during profile validation and at runtime before each call.

---

## 7. Error Handling

### 7.1 LLM Call Failures

All LLM calls are wrapped in retry logic with exponential backoff:

- **Transient failures** (network errors, 5xx responses, rate limits): retry up to 3 times with exponential backoff (1s, 4s, 16s). Log each retry.
- **Structured output validation failures** (Pydantic validation errors on evaluation responses): retry up to 3 times with the validation error message appended to the prompt, giving the model a chance to correct its output format.
- **Hard failures** (authentication errors, invalid model, 4xx responses other than rate limits): fail immediately with a clear error message. Do not retry.
- **Budget exceeded during retries**: if retries push the cost over budget, stop the loop and return the best output so far with a note explaining the early termination.

### 7.2 Partial Completion

If the loop is interrupted (Ctrl+C, crash, provider outage), the engine saves the current state to `.refine/recovery/`. On the next invocation with the same prompt and profile, the system offers to resume from the saved state rather than starting over.

```bash
$ refine "..." --profile deep-research
⚠ Found saved state from 2026-03-26T14:30:00 (iteration 2/5, 3 axes passed)
  Resume from saved state? [Y/n]
```

### 7.3 Graceful Degradation

If the evaluation model is unavailable but the generation model is working, the system can fall back to single-shot generation with a warning. If the generation model is unavailable, the system exits immediately — there is no useful fallback.

---

## 8. CLI Interface

### 8.1 Basic Usage

```bash
# Standard invocation
refine "Analyse the competitive landscape for AI meta-systems" \
  --profile deep-research \
  --tier standard \
  --output report.md

# Quick mode
refine "What are the pros and cons of Rust vs Go for CLI tools?" \
  --profile solution-engineering \
  --tier quick

# Thorough mode with explicit budget
refine "Develop a market entry strategy for the UK fintech sector" \
  --profile strategic-planning \
  --tier thorough \
  --max-budget-usd 15.00

# File input
refine --input draft-strategy.md \
  --profile adversarial-analysis \
  --tier standard

# Prompt + file context
refine "Evaluate this against the current regulatory landscape" \
  --input compliance-report.md \
  --profile deep-research
```

### 8.2 CLI Flags

```
refine [PROMPT] [OPTIONS]

Arguments:
  PROMPT                  Task description (optional if --input provided)

Options:
  --profile, -p TEXT      Refinement profile name [required]
  --tier, -t TEXT         Quality tier: quick|standard|thorough [default: standard]
  --input, -i PATH        Input file (markdown, text, or PDF)
  --output, -o PATH       Output file path [default: stdout]
  --max-budget-usd FLOAT  Override per-loop budget
  --max-iterations INT    Override max iterations
  --dry-run               Show decomposition and estimated cost without executing
  --verbose, -v           Show evaluation details during execution
  --quiet, -q             Suppress progress display, output result only
  --force                 Skip pre-flight checks (input size, model availability)
  --resume                Resume from saved state if available
  --history               Show past runs
  --replay PATH           Replay a past run's evaluation (for profile testing)
  --version               Show version
  --help                  Show help
```

### 8.3 Progress Display

During execution, the CLI displays a live progress view (suppressed with `--quiet`):

```
═══════════════════════════════════════════════════
 refine: deep-research (standard)
═══════════════════════════════════════════════════

 Setup
 └── Decomposition: 6 sub-tasks identified

 Iteration 1/5
 ├── Generating 6 sub-tasks...          done (3.2s)
 ├── Evaluating...                      done (1.1s)
 │   ├── Coverage:         ██░░ 2/3
 │   ├── Evidence Quality: ██░░ 2/3  ⚠ hard-fail
 │   ├── Coherence:        ███░ 3/3  ✓
 │   ├── Depth:            █░░░ 1/2
 │   └── Actionability:    ██░░ 2/2  ✓
 ├── Verdict: CONTINUE (2/5 passed, hard-fail unmet)
 └── Cost: $0.42 / $3.00

 Iteration 2/5
 ├── Refining: Evidence Quality, Coverage, Depth
 ├── Generating...                      done (2.8s)
 ├── Evaluating...                      done (1.0s)
 │   ├── Coverage:         ███░ 3/3  ✓
 │   ├── Evidence Quality: ███░ 3/3  ✓
 │   ├── Coherence:        ███░ 3/3  ✓
 │   ├── Depth:            ██░░ 2/2  ✓
 │   └── Actionability:    ██░░ 2/2  ✓
 ├── Verdict: STOP (all axes passed)
 └── Cost: $0.78 / $3.00

 ✓ Complete in 2 iterations ($0.78, 8.1s)
 → report.md
```

### 8.4 Output Format

The final output is a markdown file containing:

1. The synthesised result (the actual content the user asked for)
2. A metadata block at the end (inside an HTML comment so it doesn't render in most viewers but is preserved in the file):

```markdown
<!-- refine-metadata
profile: deep-research
tier: standard
iterations: 2
termination: quality_threshold_reached
cost_usd: 0.78
duration_seconds: 8.1
axes:
  coverage: 3/3 ✓
  evidence_quality: 3/3 ✓
  coherence: 3/3 ✓
  depth: 2/2 ✓
  actionability: 2/2 ✓
log: .refine/logs/2026-03-26T14-30-00.json
-->
```

### 8.5 Audit Trail

Every run produces a structured JSON log file in `.refine/logs/`. Each log entry contains the complete trace: prompts sent, responses received, evaluation scores per axis, cost per call, and the decision rationale at each loop step. These logs are structured for lnav-compatible analysis.

---

## 9. Model Abstraction Layer

### 9.1 Provider Interface

The system uses LiteLLM as its provider abstraction layer, supporting 100+ LLM providers through a unified interface. Provider-specific adapters are not needed — LiteLLM handles authentication, request formatting, and response parsing.

Explicitly tested providers at launch:

- **Anthropic** (Claude) — primary provider for generation and evaluation
- **OpenAI** (GPT) — secondary provider, useful for model diversity in evaluation
- **Ollama** (local models) — for cheap evaluation passes when hardware permits

Provider configuration uses environment variables for API keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, etc.) and the profile YAML for model selection.

### 9.2 Structured Output Enforcement

All LLM calls in the evaluation phase use PydanticAI's `output_type` parameter to enforce structured output. This ensures:

- Every evaluation returns a parseable `EvaluationResult` object
- Validation failures trigger automatic retries (up to 3 attempts, with validation error feedback)
- The loop engine never needs to parse free text from evaluation calls

Generation and synthesis calls produce free-form markdown text. They do not use structured output enforcement.

### 9.3 Cost Tracking

Every LLM call is tracked with:

- Input tokens (from provider response metadata)
- Output tokens (from provider response metadata)
- Estimated cost (computed using a built-in pricing table, keyed by model identifier)
- Cumulative totals per iteration and per loop

Cost tracking is a first-class architectural concern. The loop engine checks estimated cost against the remaining budget before every LLM call. If the estimated cost of the next call would exceed the budget, the loop terminates with `budget_exhausted` rather than proceeding and overspending.

The pricing table is a YAML file shipped with the tool and updated periodically. Users can override prices for custom or local models.

### 9.4 Model Escalation

The `start_cheap` escalation strategy:

1. First iteration uses the cheapest model in the profile's `models.generation` provider family (e.g., Haiku if the provider is Anthropic).
2. If the evaluation scores all axes at level 1, escalate to the next model tier for the next generation pass.
3. Continue escalating up to the model specified in the profile.
4. Evaluation calls always use the model specified in `models.evaluation` — they do not escalate.

The `fixed` strategy uses the configured model for all iterations. The `adaptive` strategy (Phase 3) selects models dynamically based on which axes need improvement and how much budget remains.

---

## 10. Technical Stack

### 10.1 Language & Runtime

**Python 3.12+** — chosen for PydanticAI's native ecosystem, mature LLM client libraries, and compatibility with the broadest range of ML tooling.

### 10.2 Dependencies

| Component | Library | Purpose |
|---|---|---|
| Agent framework + structured output | **PydanticAI** | Structured evaluation output, dependency injection, model abstraction |
| Model routing | **LiteLLM** (via PydanticAI) | Unified interface across LLM providers |
| CLI framework | **Typer** | Argument parsing, help generation (Click-based, with type hints) |
| Configuration | **Pydantic Settings** | YAML profile loading with schema validation |
| Logging | **structlog** | Structured JSON logging |
| Progress display | **Rich** | Terminal progress bars, styled output |
| Cost tracking | Built-in | Per-call token counting with pricing table |
| Local inference | **Ollama** (optional) | Local model execution for cheap evaluation passes |
| Template rendering | **Jinja2** | Prompt template interpolation |

### 10.3 Project Structure

```
refine/
├── cli.py                    # CLI entry point (Typer)
├── engine/
│   ├── loop.py               # Core refinement loop engine
│   ├── decomposer.py         # Task decomposition (setup phase)
│   ├── generator.py          # Generation / refinement phase
│   ├── evaluator.py          # Evaluation phase (structured output)
│   ├── auditor.py            # Convergence detection (deterministic)
│   ├── synthesiser.py        # Final assembly (teardown phase)
│   └── context.py            # Context window management, rolling summary
├── models/
│   ├── evaluation.py         # Pydantic models: EvaluationResult, AxisEvaluation
│   ├── decomposition.py      # Pydantic models: DecompositionResult, SubTask
│   ├── profile.py            # Profile configuration models
│   ├── trace.py              # Audit trail / logging models
│   └── cost.py               # Cost tracking models, pricing table
├── profiles/
│   ├── deep-research/
│   ├── solution-engineering/
│   ├── adversarial-analysis/
│   └── strategic-planning/
├── config.py                 # Global configuration, API key management
├── errors.py                 # Error types and handling
├── pricing.yaml              # Model pricing table
└── __init__.py

tests/
├── test_loop.py              # Core loop integration tests
├── test_evaluator.py         # Evaluation model validation tests
├── test_auditor.py           # Convergence detection unit tests
├── test_profiles.py          # Profile validation tests
├── test_cost.py              # Cost tracking tests
├── test_context.py           # Context window management tests
├── fixtures/
│   ├── sample_prompts.py     # Test prompts for each profile
│   └── mock_responses.py     # Canned LLM responses for deterministic testing
└── benchmarks/
    └── single_shot_vs_refined.py  # Quality comparison benchmark
```

---

## 11. Testing Strategy

### 11.1 Unit Tests

The convergence detector, cost tracker, context manager, and profile validator are all deterministic — they can be tested with conventional unit tests against known inputs and expected outputs.

### 11.2 Integration Tests with Mocked LLM

The core loop can be tested against canned LLM responses (stored in `fixtures/mock_responses.py`). This verifies that the loop engine correctly sequences phases, respects termination conditions, and handles edge cases (budget exceeded mid-iteration, evaluation returning malformed data after retries exhausted, etc.) without incurring API costs.

### 11.3 Quality Benchmarks

The `benchmarks/single_shot_vs_refined.py` script runs a set of standardised prompts through both single-shot generation and the refinement loop, then evaluates both outputs using the same evaluation profile. This produces a comparison report showing whether the refinement loop improves scores across axes, at what cost, and with what iteration count.

This benchmark is the primary evidence for the system's value proposition. It should be run whenever profiles or loop logic change.

### 11.4 Profile Testing

The `--replay` CLI flag allows re-running a past execution's evaluation against a modified profile, without re-calling the LLM for generation. This enables rapid iteration on evaluation criteria and persona prompts by replaying against cached responses.

---

## 12. Open Questions & Future Work

### 12.1 Unresolved Design Questions

**Parallel refinement candidates.** Claude Code's fan-out pattern suggests generating multiple refinement candidates per iteration and selecting the best. This improves quality but multiplies cost. The current design uses single-path refinement. Parallel candidates could be an opt-in for thorough tier in a future phase.

**Cross-task learning.** Poetiq's system improves across tasks — lessons from solving one problem improve performance on the next. The current design treats each invocation independently. A future version could maintain a persistent store of effective evaluation patterns and calibrated prompt modifications.

**Evaluation axis discovery.** Currently, axes are defined manually in profiles. A future enhancement could have the system propose axes based on the task type, validated by the user before the loop begins.

### 12.2 Future Enhancements

**DSPy optimiser integration.** Once the system has usage data (prompts, evaluations, scores across many runs), DSPy's MIPROv2 optimiser could automatically tune evaluation prompts and decomposition strategies based on measured quality outcomes. This is the path toward Poetiq-style recursive self-improvement.

**Multi-evaluator consensus.** Two different models evaluate independently, scores are reconciled. Disagreements are flagged. This addresses self-evaluation bias more robustly than model separation alone.

**MCP server mode.** Expose the refinement loop as an MCP server, allowing any MCP-compatible client to invoke refinement profiles as tools.

**Web UI.** A lightweight web interface showing progressive disclosure: the system runs autonomously but streams its working, with the ability to intervene and redirect.

**Profile marketplace.** A community repository of refinement profiles for specific domains.

---

## 13. Implementation Plan

### Phase 1: Core Loop (MVP)

Build the minimal viable system: a single refinement profile (deep-research), one provider (Anthropic via LiteLLM), the core loop (generate → evaluate → refine → audit), structured evaluation output via PydanticAI, basic CLI with progress display, cost tracking, context window management (rolling summary), and error handling with retries.

Deliverables:
- Working `refine` CLI command
- deep-research profile with all prompt templates
- EvaluationResult Pydantic model
- Convergence detector with all termination conditions
- Cost tracking with pre-call budget checks
- Rolling summary context management
- Unit tests for auditor, cost tracker, context manager
- Quality benchmark: single-shot vs. refined comparison

**Goal:** Demonstrate that the refinement loop measurably improves output quality on research tasks compared to single-shot prompting, as measured by the system's own evaluation framework and manual review.

### Phase 2: Multi-Profile & Polish

Add the remaining three built-in profiles (solution-engineering, adversarial-analysis, strategic-planning), quality tiers, file input support, model escalation, Ollama support, partial completion recovery, and `--dry-run` mode.

**Goal:** A usable tool for multiple task types with responsible cost management.

### Phase 3: Extensibility & Distribution

Add custom profile support with validation, audit trail with replay, `--history` command, comprehensive error messages, and package for distribution via pip.

**Goal:** A tool that can be shared and used by others.

### Phase 4: Intelligence Layer

Implement cross-task learning, DSPy optimiser integration, multi-evaluator consensus, and parallel refinement candidates.

**Goal:** A system that gets better at orchestration over time.

---

## Appendix A: Research Sources

### Poetiq Analysis
- Poetiq blog: "Traversing the Frontier of Superintelligence" (poetiq.ai)
- Poetiq blog: "Shattering ARC-AGI-2 State of the Art at Half the Cost" (poetiq.ai)
- Poetiq blog: "Raising the Bar on HLE and SimpleQA" (poetiq.ai)
- ARC Prize 2025 Technical Report (arxiv.org/html/2601.10904v1)
- TechTalks: "Beyond raw intelligence: How Poetiq cracked ARC-AGI-2"
- Poetiq open-source ARC-AGI solver (github.com/poetiq-ai)

### Pinboard Research (processed via MCP)
- BuilderIO/micro-agent — test-driven LLM code generation loop
- Simon Willison on OpenAI Skills — filesystem-based capability pattern
- Claude Code patterns — plan mode, cost capping, fan-out
- Engineering Ladders (jorgef) — multi-axis evaluation framework
- llmfit — hardware-aware model selection
- lnav — structured log analysis
- Project Guidelines (wearehive) — config validation, feature-based organisation

### Structured Generation Landscape
- PydanticAI — agent framework with structured output, evaluation, graph support
- pydantic-deep (vstorm-co) — composable deep agent with cost tracking, skills, planning
- Instructor (567-labs) — Pydantic-validated LLM output (evaluated, superseded by PydanticAI)
- Outlines / XGrammar — constrained decoding for local models
- DSPy (Stanford NLP) — declarative LLM programming with optimisers
- DEV Community: "Top 5 Structured Output Libraries for LLMs in 2026"
- Let's Data Science: "How Structured Outputs and Constrained Decoding Work"

---

## Appendix B: Glossary

**Axis** — A single dimension of quality assessment (e.g., Coverage, Coherence). Each axis has 4 progressive levels and a target threshold.

**Convergence** — The point at which further refinement iterations produce diminishing returns, triggering loop termination.

**Decomposition** — The process of breaking a complex prompt into sub-tasks or sub-questions that can be addressed independently.

**Evaluation persona** — A role-based system prompt that frames the evaluator's perspective and priorities (e.g., "rigorous research auditor").

**Hard-fail axis** — An evaluation axis that must pass its target before the loop can terminate, regardless of other scores or diminishing returns.

**Model escalation** — The strategy of starting with a cheap/fast model and upgrading to a more capable model only when the cheaper model's output is insufficient.

**Refinement profile** — A filesystem-based configuration defining evaluation axes, loop parameters, model settings, and prompt templates for a specific task type.

**Refinement style** — The strategy used for targeted refinement and the context-passing behaviour: additive (fill gaps), eliminative (narrow options), dialectical (alternate perspectives), or stress-test (challenge assumptions).

**Rolling summary** — Context management strategy where each iteration replaces (rather than appends to) the working output, keeping context size roughly constant regardless of iteration count.

**Self-audit** — The deterministic convergence check that evaluates whether the refinement loop should continue or terminate, based on quality trajectory, hard-fail status, cost, and iteration count.

**Structured output** — LLM responses validated against a Pydantic schema, ensuring machine-parseable evaluation data. Enforced via PydanticAI's `output_type` parameter.

---

## Appendix C: Changelog

### v0.2 (2026-03-26)
- Separated setup/loop/teardown phases — decomposition and synthesis no longer described as part of the iterative loop
- Resolved Instructor/PydanticAI dependency overlap — PydanticAI is the sole structured output and agent framework
- Removed Task Router — profile selection is explicit via `--profile` flag; auto-classification deferred to future work
- Added Input Handling section (§3) — file input, stdin, input size limits
- Added axis weights and hard-fail axes to profile schema
- Added `min_target_floor` to prevent Quick tier producing useless output
- Specified aggregate score formula and moved computation from LLM to engine
- Added stress-test refinement style to feedback architecture (§5.3)
- Added Evaluator Independence section (§5.4) addressing self-evaluation bias
- Made convergence detection deterministic (not an LLM call) with explicit algorithm
- Added Context Window Management section (§6) with rolling summary strategy
- Added Error Handling section (§7) — retries, partial completion recovery, graceful degradation
- Added Testing Strategy section (§11) — unit tests, integration tests, quality benchmarks, profile testing
- Added tests directory to project structure
- Resolved CLI framework choice (Typer)
- Added Jinja2 and Rich to dependencies
- Added pricing.yaml, errors.py, context.py, decomposition.py to project structure
- Removed `max_per_session_usd` (undefined concept; per-loop budget is sufficient)
- Added metadata as HTML comment in output format (non-rendering, machine-readable)
- Added `--dry-run`, `--force`, `--resume`, `--input`, `--verbose`, `--quiet` flags
- Expanded Phase 1 deliverables to include cost tracking, context management, error handling, and benchmark
