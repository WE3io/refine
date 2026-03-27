# Research Synthesis: Refinement Loop Orchestrator

Generated: 2026-03-26
Sources processed: 20 of 25 manifest items (5 Tier 3 background items skipped as low-value)

---

## Source Extracts (in recommended reading order)

### 1. BuilderIO/micro-agent
URL: https://github.com/BuilderIO/micro-agent

- **Core idea:** A CLI tool that uses test-driven development as a feedback signal for LLM code generation — it writes a test, generates code, runs the test, and iterates until tests pass (up to a configurable max of 10 iterations).
- **Applicable pattern:** The generate-then-verify loop using an external oracle (test runner) is directly transferable. The orchestrator could generalize this: instead of tests, use task-specific evaluation functions (rubrics, assertion checks, LLM-as-judge) as the pass/fail gate in each refinement cycle.
- **Key detail:** Supports multiple LLM backends (OpenAI, Anthropic, Ollama, Groq) via a pluggable provider model. Uses a multi-agent pattern for visual tasks where Claude evaluates fidelity and GPT-4o generates corrections.
- **Limitation/caveat:** Scoped narrowly to single-function code generation. Its loop mechanics are simple (binary pass/fail) and would need richer evaluation semantics for cognitive tasks like research or strategic planning.

---

### 2. OpenAI Skills Adoption (Simon Willison)
URL: https://simonwillison.net/2025/Dec/12/openai-skills/

- **Core idea:** "Skills" are a lightweight pattern for extending LLM capabilities — a folder containing a Markdown file with domain instructions that the model reads before executing a task. Multiple platforms (ChatGPT, Codex CLI, Claude) have converged on this filesystem-based discovery pattern.
- **Applicable pattern:** Task-specific evaluation profiles in the orchestrator could be implemented as skill files — Markdown documents defining the evaluation rubric, refinement strategy, and domain constraints for each cognitive task type (research, adversarial analysis, etc.).
- **Key detail:** GPT-5.2 demonstrated self-auditing behavior: after rendering a PDF, it detected a font incompatibility and autonomously corrected it. This shows models can self-evaluate output quality within a single turn when given clear quality criteria.
- **Limitation/caveat:** Skills are static documents with no built-in feedback loop or evaluation metric. They improve first-shot quality but do not themselves implement iterative refinement — that orchestration layer must be built separately.

---

### 3. MCP Servers Directory
URL: https://mcp.so/

- **Core idea:** MCP (Model Context Protocol) is Anthropic's open-source standard for connecting LLMs to external data sources and tools via a client-server architecture, enabling secure, modular tool orchestration.
- **Applicable pattern:** The orchestrator could expose its refinement loop steps (evaluate, refine, audit) as MCP tools/resources, allowing any MCP-compatible LLM client to invoke them. This makes the loop composable and interoperable rather than monolithic.
- **Key detail:** MCP servers expose three resource types: Resources (data/files), Tools (callable actions), and Prompts (templated interactions). Each server manages its own auth boundaries, so API keys never need to be shared with the LLM provider.
- **Limitation/caveat:** MCP is primarily a connectivity protocol, not an orchestration framework. It provides plumbing for tool use but offers no built-in support for iteration control, cost tracking, or evaluation logic.

---

### 4. Claude Code Cheat Sheet
URL: https://cc.storyfox.cz/

- **Core idea:** Reference guide for Claude Code's agent modes, commands, configuration, and workflow patterns including plan mode, worktrees, and batch processing.
- **Applicable pattern:** Several patterns are directly relevant: Plan Mode (read-only analysis before execution) maps to a "pre-flight evaluation" step; configurable effort levels (low/med/high/max) map to cost control tiers; the `--max-budget-usd` flag is a concrete implementation of cost capping; and context compaction at ~95% capacity demonstrates handling long refinement chains.
- **Key detail:** Batch processing auto-creates isolated worktrees for 5-30 parallel tasks, demonstrating a fan-out/fan-in pattern applicable to parallel evaluation of multiple refinement candidates.
- **Limitation/caveat:** Patterns are observable but not extractable as reusable components — they would need to be reimplemented.

---

### 5. Prompt Engineering 101
URL: https://hackernoon.com/prompt-engineering-101-i-unveiling-principles-and-techniques-of-effective-prompt-crafting

- **Core idea:** A survey of prompt engineering fundamentals emphasizing clarity, structured output formats, few-shot examples, and a four-step iterative cycle: write, execute, analyze errors, improve, repeat.
- **Applicable pattern:** The iterative prompt refinement cycle (write → execute → analyze → improve) is the exact loop the orchestrator formalizes. Emphasis on structured output (JSON/XML) maps to the "evaluate" step — outputs should be machine-parseable so evaluation functions can process them programmatically.
- **Key detail:** Temperature and Top-P parameters as control levers: near-zero temperature for deterministic evaluation passes, higher values for creative generation passes. The orchestrator should vary LLM parameters between generate and evaluate phases.
- **Limitation/caveat:** Covers basics without addressing multi-turn refinement, cost management, or automated evaluation. The iterative cycle described is manual and human-driven.

---

### 6. HBR: Structured Approach to Prompts
URL: https://hbr.org/2023/11/improve-your-companys-use-of-ai-with-a-structured-approach-to-prompts

- **Core idea:** Proposes the PQAM (Prompt-Query Alignment Model) framework with three components: a curated prompt library, prompt customization layer, and feedback loop for continuous refinement.
- **Applicable pattern:** The four prompt-type taxonomy (Query, Clarification, Comparison, Prediction) maps to task-specific evaluation profiles. The orchestrator could use different prompt types at different loop stages — Query for generation, Clarification for self-audit, Comparison for adversarial evaluation, Prediction for strategic planning outputs.
- **Key detail:** Emphasizes step-by-step reasoning prompts and task decomposition — directly applicable to structuring the refinement loop as a chain of explicit reasoning steps rather than monolithic re-generation.
- **Limitation/caveat:** Oriented toward organizational adoption and human-in-the-loop workflows, not automated CLI tooling.

---

### 7. OpenAssistantGPT
URL: https://www.openassistantgpt.io/

- **Core idea:** An open-source no-code platform for building chatbots using OpenAI's Assistants API with RAG (retrieval-augmented generation), web crawling for data ingestion, and embeddable deployment.
- **Applicable pattern:** The data ingestion pipeline (crawl → vectorize → retrieve) demonstrates how the orchestrator could handle the "deep research" task type: ingest source material first, then run the refinement loop with retrieval-grounded generation rather than pure generation.
- **Key detail:** Measures outcomes via support metrics (35% ticket reduction, 60% faster resolution). This outcome-based evaluation model suggests the orchestrator should track measurable quality metrics across refinement iterations, not just pass/fail.
- **Limitation/caveat:** Focused on customer support chatbots, not cognitive task orchestration. RAG pattern is relevant but platform is a hosted SaaS, not a reusable library.

---

### 8. GPT Prompting Tool
URL: https://mitenmit.github.io/gpt/

- **Core idea:** Client-side SPA prompt builder.
- **Applicable pattern:** None extractable — the page requires JavaScript execution and returned no substantive content via static fetch.
- **Key detail:** N/A
- **Limitation/caveat:** FAILED — no content could be extracted.

---

### 9. awesome-chatgpt-prompts
URL: https://github.com/f/awesome-chatgpt-prompts

- **Core idea:** The largest open-source prompt library (154k+ GitHub stars), offering curated role-based prompts designed for cross-model compatibility, available in CSV, Markdown, and Hugging Face dataset formats.
- **Applicable pattern:** The role-based prompt pattern (assigning the LLM a specific expert persona) is directly applicable to evaluation profiles. Each cognitive task type could have a dedicated evaluator persona (e.g., "You are a rigorous research auditor" for deep research, "You are a red-team adversary" for adversarial analysis).
- **Key detail:** Prompts available as structured data (CSV/JSON) enable programmatic loading. The project also offers an MCP server and CLI integration, demonstrating how a prompt library can be consumed by automated tooling.
- **Limitation/caveat:** Focused on single-turn prompt examples, not multi-turn refinement workflows. No evaluation logic, iteration control, or quality metrics included.

---

### 10. Clean Code Summary
URL: https://erik-uus.gitbook.io/clean-code/

- **Core idea:** Summary of Robert C. Martin's "Clean Code" principles — software craftsmanship disciplines around naming, functions, error handling, and design patterns.
- **Applicable pattern:** Clean code principles (single responsibility, meaningful naming, small composable functions, clear error handling) should inform the orchestrator's internal architecture — each loop stage (generate, evaluate, refine, audit) should be a small, independently testable module with clear interfaces.
- **Key detail:** Cross-language adaptation (Java to PHP examples) demonstrates that good design principles are language-agnostic, reinforcing the value of a clean internal API supporting multiple LLM backends.
- **Limitation/caveat:** Minimal content extractable from the page. No specific architectural patterns beyond the general principles.

---

### 11. decent-code Guide
URL: https://robatwilliams.github.io/decent-code/

- **Core idea:** A concise reference for writing better code and conducting effective code reviews, organized around naming, structure, functional quality, testing, and process discipline.
- **Applicable pattern:** The orchestrator's self-auditing layer could codify quality criteria into checklists that evaluation passes run against. The "fail fast, detect problems early" principle maps to early-exit conditions in refinement loops — if output quality is clearly poor, stop refining and re-generate.
- **Key detail:** Separating "why" from "what" in documentation informs how the orchestrator should log its reasoning traces vs. output artifacts. Splitting large units into focused sub-units informs task decomposition.
- **Limitation/caveat:** Oriented toward web frontend development. No LLM-specific or iterative-process content.

---

### 12. Project Guidelines
URL: https://github.com/wearehive/project-guidelines

- **Core idea:** Comprehensive JavaScript project best practices covering git workflow, environments, dependencies, testing, code structure, style enforcement, logging, and API design.
- **Applicable pattern:** Validate config before app startup — critical for a CLI tool that needs valid API keys and evaluation profiles before entering a refinement loop. Organize files by feature rather than by role — applicable to how task-specific evaluation profiles should be structured.
- **Key detail:** Feature-based organization means all "research-task" files (prompts, evaluators, config) live together rather than being split across generic directories.
- **Limitation/caveat:** JavaScript/Node-centric. Principles transfer but specific tooling may not apply.

---

### 13. llmfit
URL: https://github.com/AlexsJones/llmfit

- **Core idea:** A terminal tool that scores hundreds of LLM models against your hardware (RAM, CPU, GPU) to determine which models will run effectively, supporting Ollama and llama.cpp.
- **Applicable pattern:** Directly relevant to cost-control and model-selection. Before entering a refinement loop, the orchestrator could profile hardware to select the best-fitting local model. The multi-dimensional scoring (Quality, Speed, Fit, Context) is a template for how evaluation profiles could weight different criteria per task type.
- **Key detail:** Dynamic quantization — testing progressively lower quality levels to find the best version that fits in memory — is analogous to model-escalation strategies in refinement loops: start with a small fast model for drafting, escalate to a larger model for final refinement.
- **Limitation/caveat:** Solves "can I run this model?" but not "is this model's output good enough for this task?"

---

### 14. Use One Big Server
URL: https://specbranch.com/posts/one-big-server/

- **Core idea:** Most organizations adopt unnecessarily complex distributed architectures when a single powerful server would be cheaper, simpler, and sufficient. Serverless can cost 25x more than dedicated hardware.
- **Applicable pattern:** The orchestrator should not over-engineer infrastructure. For cognitive tasks generating modest request volumes, a single server with local models (Ollama) will be far cheaper than per-invocation cloud pricing. Vertical scaling beats horizontal for workloads under 10k QPS.
- **Key detail:** Cost analysis showing serverless is viable only for genuinely bursty workloads. Scheduled deep-research tasks favor dedicated machines.
- **Limitation/caveat:** Applies to infrastructure decisions, not the orchestrator's logic layer.

---

### 15. Venice AI
URL: https://venice.ai/

- **Core idea:** Privacy-focused AI platform offering 30+ models with a permissionless API, emphasizing prompt confidentiality.
- **Applicable pattern:** Could serve as one backend API provider. Privacy-first design is relevant for orchestrator use cases involving sensitive strategic planning. The permissionless API model means no approval gates for autonomous agent usage.
- **Key detail:** Free tier offers 10 daily text prompts, Pro at $18/month unlimited. For cost-controlled refinement loops, the orchestrator could use free tiers for evaluation passes while reserving higher-quality models for generation.
- **Limitation/caveat:** Free tier would be consumed quickly by iterative loops. Privacy guarantees are vendor claims.

---

### 16. Ollama
URL: https://ollama.com/

- **Core idea:** Platform for running open-source LLMs locally with a simple CLI, supporting 40,000+ integrations.
- **Applicable pattern:** Prime candidate for the orchestrator's local inference backend. One-line install and CLI-driven model management align perfectly with a CLI-based orchestrator. Broad integration ecosystem (LangChain, LlamaIndex, n8n) means the orchestrator can compose with existing tooling.
- **Key detail:** Ability to switch between models via simple commands enables model-escalation strategies within refinement loops — start with a small fast model for drafting, escalate to a larger model for final refinement, all running locally. REST API makes programmatic integration straightforward.
- **Limitation/caveat:** Local execution constrained by hardware. For large models (70B+), cloud APIs may still be necessary.

---

### 17. 30+ Effective Prompts
URL: https://dev.to/arjuncodess/30-prompts-that-are-short-silly-but-highly-effective-examples-504c

- **Core idea:** Creative prompt patterns using playful reframing (analogies, persona shifts, format conversions) to make LLM outputs more engaging and comprehensible.
- **Applicable pattern:** The orchestrator's evaluation profiles could use reframing as a self-auditing heuristic — after generating complex research output, run a simplification pass using analogy-based prompts. If the LLM cannot restate the finding simply, the original output may be confused or shallow.
- **Key detail:** Persona-shift technique can serve as multi-perspective evaluation: generate the same analysis from multiple framings and check for consistency. Inconsistencies across framings reveal weak reasoning. Format-conversion prompts test whether core insights survive radical reformulation.
- **Limitation/caveat:** Engagement-oriented, not rigor-oriented. Useful for "can this be understood?" but not "is this factually correct?"

---

### 18. devenv
URL: https://devenv.sh/

- **Core idea:** Nix-based tool for creating reproducible, declarative development environments with sub-100ms activation, supporting 50+ languages and pre-configured services.
- **Applicable pattern:** The orchestrator could use devenv to define its runtime environment declaratively — ensuring consistent LLM tool versions, API client libraries, and evaluation dependencies. Process-management feature (process-compose) relevant for running sub-processes (local model servers, evaluation workers) in a coordinated way.
- **Key detail:** Sub-100ms activation and intelligent caching align with the orchestrator's need for fast iteration cycles. Composability for monorepo setups means different task profiles could each have their own devenv configuration.
- **Limitation/caveat:** Requires Nix, which has a steep learning curve. Simpler alternatives (Docker, mise) may be more practical for broad distribution.

---

### 19. lnav (Log File Navigator)
URL: http://lnav.org/

- **Core idea:** Terminal-based log file viewer with automatic format detection, decompression, multi-file merge, and SQLite-backed querying — zero server setup required.
- **Applicable pattern:** The orchestrator will generate extensive logs across refinement iterations. lnav is ideal for debugging and auditing loops post-hoc. Multi-file merge correlates orchestrator logs with API response logs and cost logs in a single view. SQLite query interface enables analytical questions like "show me all iterations where the evaluation score decreased."
- **Key detail:** Automatic format detection and real-time decompression mean the orchestrator can write structured logs (JSON, custom formats) and compressed archives without worrying about tooling compatibility. Supports the self-auditing requirement.
- **Limitation/caveat:** Read-only analysis tool. Helps understand past runs but does not feed back into live decision loops.

---

### 20. Engineering Ladders
URL: https://github.com/jorgef/engineeringladders

- **Core idea:** A framework for evaluating engineering roles across five axes (Technology, System, People, Process, Influence), with progressive levels from entry to senior.
- **Applicable pattern:** The five-axis evaluation model is a strong template for task-specific evaluation profiles. Instead of a single "quality score," evaluate LLM outputs across multiple independent axes — e.g., for deep research: Accuracy, Depth, Novelty, Coherence, Actionability. Each axis has progressive levels, which maps to quality thresholds the refinement loop targets. The orchestrator stops refining when all axes meet their target level.
- **Key detail:** Cumulative progression model (each level builds on previous) informs how refinement iterations should work: each pass should build on previous output rather than starting from scratch. Emphasis on qualitative feedback over rigid checklists suggests the evaluation layer should produce actionable feedback the LLM can act on, not just numeric scores.
- **Limitation/caveat:** Designed for human career development. The mapping to LLM evaluation is analogical. Specific axis definitions don't transfer — domain-specific axes needed for each cognitive task type.

---

## Synthesis

### Recurring Patterns

1. **Generate → Evaluate → Refine loops are converging as a standard pattern.** micro-agent implements it for code (with tests as oracle), Claude Code implements it via Plan Mode, and prompt engineering literature describes it as the core workflow. The key differentiator for the proposed orchestrator is generalizing the evaluation oracle beyond binary pass/fail to multi-dimensional quality assessment.

2. **Filesystem-based configuration is the consensus pattern.** Skills (Markdown files in folders), MCP servers (JSON configs), and devenv (Nix files) all use discoverable filesystem structures. Task-specific evaluation profiles should follow this pattern — a directory of Markdown/YAML files defining rubrics, personas, and constraints per task type.

3. **Multi-provider model abstraction is essential.** micro-agent, llmfit, Ollama, and Venice all demonstrate that real-world LLM tooling must support multiple backends. The orchestrator needs a provider-agnostic interface with cost-aware routing (local models for cheap evaluation passes, cloud APIs for high-quality generation).

4. **Role-based personas improve LLM output quality.** awesome-chatgpt-prompts, the effective-prompts collection, and HBR's structured approach all emphasize that assigning expert personas (evaluator, auditor, adversary) produces more focused output. The orchestrator's evaluation layer should use dedicated personas per evaluation dimension.

5. **Cost control is a first-class architectural concern.** Claude Code's `--max-budget-usd`, llmfit's hardware profiling, and the "one big server" philosophy all treat cost as a design constraint, not an afterthought. The orchestrator needs per-loop and per-session cost capping, with model-escalation strategies (start cheap, escalate only when needed).

6. **Structured/machine-parseable output enables automated evaluation.** Multiple sources emphasize JSON/XML structured output. The orchestrator should enforce structured generation for all LLM outputs to enable programmatic evaluation rather than pattern-matching against free text.

### Recommended Stack

Based on the collected research:

| Component | Recommendation | Rationale |
|-----------|---------------|-----------|
| **Local LLM runtime** | Ollama | CLI-native, broad model support, REST API, zero-config |
| **Cloud LLM APIs** | Anthropic (Claude), OpenAI | micro-agent validates multi-provider; both have structured output support |
| **Configuration format** | Markdown + YAML frontmatter | Follows the Skills pattern; human-readable, git-friendly |
| **Evaluation profiles** | Filesystem-based skill directories | One directory per task type, containing rubric.md, personas.md, constraints.yaml |
| **Cost tracking** | Built-in, per-iteration token counting | Follow Claude Code's --max-budget-usd pattern |
| **Logging** | Structured JSON logs, lnav-compatible | Enables post-hoc analysis with SQLite queries |
| **Environment management** | Docker or mise (not Nix) | devenv is powerful but Nix's learning curve is a barrier |
| **Language** | Python or TypeScript | Both have mature LLM client libraries; Python has edge for ML tooling |
| **Model selection** | llmfit-style hardware profiling | Auto-select best local model based on available resources |

### Open Questions

1. **How should multi-dimensional evaluation scores be aggregated?** The engineering ladders model suggests independent axes with minimum thresholds, but how do you weigh competing dimensions (e.g., depth vs. conciseness in research output)?

2. **What is the optimal iteration budget?** micro-agent uses a fixed max of 10 iterations. Should the orchestrator use fixed limits, diminishing-returns detection (stop when score improvement < threshold), or cost-based cutoffs?

3. **How should the refinement prompt incorporate previous evaluation feedback?** Should the LLM see its own previous output + evaluation critique (full context), or just the critique (to avoid anchoring on flawed output)?

4. **What evaluation architecture performs best: LLM-as-judge, rubric-based scoring, or multi-agent debate?** None of the collected sources compare these approaches empirically for cognitive tasks.

5. **How should the orchestrator handle tasks where evaluation is inherently subjective?** Strategic planning and adversarial analysis have no clear "correct answer" — the evaluation criteria are themselves debatable.

6. **What structured generation library should be used?** The Pinboard collection had zero bookmarks about DSPy, Instructor, Outlines, or similar tools. This is the largest gap in the research base.

7. **How should the orchestrator handle context window limits during long refinement chains?** Claude Code's "context compaction at 95%" is one approach, but losing early-iteration context could cause regression.

### Design Implications

Based on the evidence collected, the orchestrator should:

1. **Adopt the micro-agent loop as the core primitive**, but replace binary pass/fail with multi-axis evaluation profiles (inspired by engineering ladders). Each axis gets a target threshold; the loop continues until all axes pass or the cost budget is exhausted.

2. **Implement evaluation profiles as filesystem-based skills** — Markdown files defining personas, rubrics, and constraints per task type. This follows the converged pattern across Claude, ChatGPT, and Codex CLI.

3. **Use different LLM configurations for generation vs. evaluation** — higher temperature for creative generation, near-zero for deterministic evaluation. Consider using different models entirely (cheap/fast for evaluation, powerful for generation).

4. **Build a provider-agnostic model abstraction** supporting Ollama (local), Anthropic, OpenAI, and Venice, with cost-aware routing that prefers local models when hardware permits.

5. **Enforce structured output (JSON) for all LLM responses** to enable programmatic evaluation. Use the "reframing test" (can the output be restated simply?) as a self-auditing heuristic.

6. **Cap costs at multiple levels**: per-iteration token budget, per-loop total budget, and per-session budget. Implement model-escalation (start small, escalate on failure) and model-degradation (fall back to cheaper models when budget runs low).

7. **Log everything in structured JSON format** with lnav-compatible formatting. Each iteration should produce a complete audit trail: prompt, response, evaluation scores per axis, cost, decision rationale.

8. **Validate all configuration before entering the loop** — API keys, model availability (via llmfit-style checks), evaluation profile completeness. Fail fast and loud.

9. **Support parallel evaluation candidates** (Claude Code's fan-out pattern) — generate multiple refinement candidates per iteration and evaluate them all, selecting the best rather than relying on single-path refinement.

10. **Fill the research gap on structured generation and LLM evaluation frameworks** — the Pinboard collection has no material on DSPy, Instructor, Outlines, LMQL, or similar tools. These should be the first priority for additional research outside the bookmark collection.
