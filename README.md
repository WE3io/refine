# refine

A CLI tool that wraps LLM API calls in iterative refinement loops to produce higher-quality outputs for complex cognitive tasks.

Instead of a single prompt-and-response, `refine` decomposes a task, generates an initial response, evaluates it against task-specific quality criteria, and refines through targeted iteration — stopping when quality thresholds are met or the cost budget is exhausted.

```
Setup (decompose) → Loop (generate → evaluate → refine → audit) × N → Teardown (synthesise)
```

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Authentication

`refine` resolves Anthropic credentials using a three-tier cascade:

| Priority | Source | How it's used |
|---|---|---|
| 1 | `ANTHROPIC_API_KEY` | Standard PydanticAI agent |
| 2 | `ANTHROPIC_AUTH_TOKEN` | PydanticAI via `AsyncAnthropic(auth_token=...)` |
| 3 | `claude` CLI on PATH | Shells out to `claude -p` (uses Claude Code's own auth) |

**Inside Claude Code / Claude Desktop:** auth is automatic — the tool detects the CLI and uses it as a fallback when no API key is set.

**Standalone use with full model access:**

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

## Usage

```
refine [PROMPT] [OPTIONS]
```

### Basic examples

```bash
# Research task with default settings
refine "Analyse the competitive landscape for AI code editors"

# Quick draft — fewer iterations, lower cost
refine "Pros and cons of Rust vs Go for CLI tools" --tier quick

# Thorough analysis — more iterations, higher quality targets
refine "Develop a market entry strategy for UK fintech" --tier thorough

# Save to file
refine "State of WebAssembly adoption in 2026" -o report.md
```

### Working with files

```bash
# Refine an existing draft
refine --input draft.md

# Analyse a document with a specific question
refine "Evaluate this against current market conditions" --input business-plan.md
```

### Controlling cost and iterations

```bash
# Set a strict budget
refine "..." --max-budget-usd 1.00

# Limit to 1 iteration (generate + evaluate only, no refinement)
refine "..." --max-iterations 1

# Use a cheaper model for all phases
refine "..." --model claude-haiku-4-5
```

### Options

| Flag | Short | Description |
|---|---|---|
| `--profile` | `-p` | Refinement profile name (default: `deep-research`) |
| `--tier` | `-t` | Quality tier: `quick`, `standard`, `thorough` (default: `standard`) |
| `--input` | `-i` | Input file path (markdown, text) |
| `--output` | `-o` | Output file path (default: stdout) |
| `--model` | `-m` | Override all models (e.g. `claude-haiku-4-5`) |
| `--max-budget-usd` | | Override per-loop cost budget |
| `--max-iterations` | | Override maximum iteration count |
| `--dry-run` | | Show decomposition and cost estimate without executing |
| `--verbose` | `-v` | Show evaluation details during execution |
| `--quiet` | `-q` | Suppress progress, output result only |
| `--force` | | Skip pre-flight checks (input size warnings) |

## Quality tiers

| Tier | Targets | Max iterations | Budget | Use when |
|---|---|---|---|---|
| `quick` | Default - 1 (floor: 2) | 2 | 50% of base | Speed matters more than polish |
| `standard` | As defined in profile | 5 | 100% of base | Normal use |
| `thorough` | Default + 1 (cap: 4) | 8 | 200% of base | High-stakes output worth the spend |

## How it works

Each run follows three phases:

**1. Decomposition** — The prompt is broken into sub-tasks using a task-specific strategy (question tree for research, constraint mapping for solutions, etc.).

**2. Iterative loop** — For each iteration:
- **Generate** content for each sub-task (or refine from previous iteration)
- **Evaluate** against multi-axis quality criteria (e.g. coverage, evidence quality, coherence, depth, actionability)
- **Audit** — deterministic check: all axes pass? budget left? diminishing returns? Continue or stop.

**3. Synthesis** — Sub-task outputs are assembled into a coherent final document.

The loop terminates when:
1. All quality axes meet their targets
2. Cost budget is exhausted
3. Improvement plateaus for 2 consecutive iterations
4. Maximum iterations reached

## Evaluation axes (deep-research profile)

| Axis | Weight | Hard-fail | What it measures |
|---|---|---|---|
| Coverage | 1.0 | No | Has the question space been fully explored? |
| Evidence Quality | 1.2 | Yes | Are claims supported by credible sources? |
| Coherence | 1.0 | No | Is the argument internally consistent? |
| Depth | 0.8 | No | Does the analysis go beyond surface-level? |
| Actionability | 0.8 | No | Can the reader act on the findings? |

Hard-fail axes must pass before the loop can exit, regardless of other scores.

## Output

The final output is markdown with a metadata block (HTML comment, non-rendering):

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
-->
```

Every run also writes a full JSON audit trail to `.refine/logs/`.

## Tests

```bash
pytest              # run all tests
pytest -v           # verbose output
pytest tests/test_auditor.py   # just the convergence detector tests
```

## Project structure

```
.
├── refine/
│   ├── __init__.py
│   ├── cli.py                    # CLI entry point (Typer + Rich)
│   ├── config.py                 # Settings, auth resolution, env loading
│   ├── errors.py                 # Error types
│   ├── engine/
│   │   ├── loop.py               # Core refinement loop orchestrator
│   │   ├── decomposer.py         # Task decomposition (setup)
│   │   ├── generator.py          # Generation + refinement
│   │   ├── evaluator.py          # Multi-axis evaluation
│   │   ├── auditor.py            # Convergence detection (deterministic)
│   │   ├── synthesiser.py        # Final assembly (teardown)
│   │   ├── context.py            # Context window management
│   │   ├── llm.py                # LLM abstraction (PydanticAI + claude -p fallback)
│   │   └── templates.py          # Jinja2 template rendering
│   ├── models/
│   │   ├── evaluation.py         # EvaluationResult, AxisEvaluation
│   │   ├── decomposition.py      # DecompositionResult, SubTask
│   │   ├── profile.py            # Profile config + loading
│   │   ├── trace.py              # Audit trail models
│   │   └── cost.py               # Cost tracking + pricing
│   └── profiles/
│       └── deep-research/
│           ├── profile.yaml      # Axes, models, budget, loop config
│           ├── decomposition.md  # Decomposition prompt template
│           ├── generation.md     # Initial generation prompt template
│           ├── refinement.md     # Targeted refinement prompt template
│           ├── evaluation.md     # Multi-axis evaluation prompt template
│           └── synthesis.md      # Final assembly prompt template
├── tests/
│   ├── test_auditor.py           # Convergence detection tests
│   ├── test_context.py           # Context window management tests
│   ├── test_cost.py              # Cost tracking tests
│   ├── test_profiles.py          # Profile loading tests
│   └── test_loop.py              # Integration tests (mocked LLM)
├── docs/
│   ├── spec-v2.md                # Design specification
│   ├── research-manifest.md      # Curated bookmark research
│   └── research-synthesis.md     # Research extraction + synthesis
├── pyproject.toml
└── README.md
```
