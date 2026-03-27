# Implementation Plan: `refine research` Subcommand

**Status:** Ready for implementation
**Estimated effort:** ~8 new files, ~2 modified files, ~15 test files
**Dependencies to add:** `httpx>=0.27,<1` (already indirect via anthropic SDK)

---

## Overview

A new CLI subcommand (`refine research`) that queries a user's Pinboard bookmarks, curates them by relevance to a research topic, optionally extracts content from the URLs, and produces markdown documents that can be fed into the main `refine` command as `--input`.

Two-phase workflow matching the manual process documented in `docs/research-manifest.md` and `docs/research-synthesis.md`:

- **Phase 1 (Discover + Curate)**: Query Pinboard API by tags and keywords → deduplicate → LLM-rank by relevance → produce tiered manifest
- **Phase 2 (Extract + Synthesise)**: Fetch each URL → LLM-summarise per source → produce synthesis document

## Design Decisions

1. **New subcommand** (`refine research`), not a new profile or flag on the existing command
2. **Direct Pinboard API calls** via httpx — no MCP dependency, works outside Claude Code
3. **httpx** for all HTTP (Pinboard API + URL fetching)
4. **LLM calls reuse** existing `call_llm_text` and `call_llm_structured` from `refine/engine/llm.py`
5. **Cost tracking** reuses existing `CostTracker`
6. **Auth**: `PINBOARD_TOKEN` from `.env` (already documented in `.env.example`)
7. **No changes to existing engine modules, profiles, or models** — only `cli.py` (2 lines), `config.py` (1 line), `errors.py` (3 new classes)
8. **Default model**: `claude-haiku-4-5` for all research LLM calls (many small calls, cost > quality)

---

## New Files

```
refine/research/
    __init__.py              # Package marker
    cli.py                   # Typer subcommand definition
    pinboard.py              # Pinboard API client (httpx, rate limiting)
    models.py                # Pydantic models for bookmarks, manifest, synthesis
    discover.py              # Phase 1a: tag mapping + bookmark fetching
    curate.py                # Phase 1b: LLM relevance ranking + tiering
    extract.py               # Phase 2a: URL content fetching
    synthesise.py            # Phase 2b: LLM summarisation + synthesis
    prompts.py               # Prompt string constants
    render.py                # Markdown rendering for manifest and synthesis docs

tests/
    test_pinboard.py         # Pinboard client (mocked HTTP)
    test_models_research.py  # Model validation
    test_curate.py           # Curation pipeline (mocked LLM)
    test_discover.py         # Discovery logic
    test_extract.py          # Content extraction (mocked HTTP)
    test_render.py           # Markdown rendering

tests/fixtures/
    pinboard_tags.json       # Sample API response
    pinboard_bookmarks.json  # Sample API response
```

## Modified Files

| File | Change | Size |
|---|---|---|
| `refine/cli.py` | Import + register research subcommand | 2 lines |
| `refine/config.py` | Add `pinboard_token` field to `Settings` | 1 line |
| `refine/errors.py` | Add `PinboardAPIError`, `PinboardAuthError`, `ContentExtractionError` | ~20 lines |
| `pyproject.toml` | Add `httpx>=0.27,<1` to dependencies | 1 line |

---

## Models (`refine/research/models.py`)

```python
class PinboardBookmark(BaseModel):
    """Raw bookmark from Pinboard API."""
    href: str                    # URL
    description: str             # Title
    extended: str = ""           # Notes
    tags: str = ""               # Space-separated tags
    time: str                    # ISO 8601 timestamp

    @property
    def tag_list(self) -> list[str]: ...
    @property
    def saved_date(self) -> str: ...


class RelevanceTier(str, Enum):
    TIER_1 = "tier_1"           # Directly applicable (score >= 0.7)
    TIER_2 = "tier_2"           # Strongly relevant (score >= 0.4)
    TIER_3 = "tier_3"           # Background/supporting (score >= 0.2)
    EXCLUDED = "excluded"       # Not relevant (score < 0.2)


class ScoredBookmark(BaseModel):
    bookmark: PinboardBookmark
    relevance_score: float       # 0.0–1.0
    relevance_rationale: str
    tier: RelevanceTier


class TagInfo(BaseModel):
    tag: str
    count: int
    relevance: str = ""          # LLM-assigned note


# Structured output models for LLM calls
class BookmarkScore(BaseModel):
    url: str
    score: float                 # 0.0–1.0
    rationale: str
    tier: str                    # tier_1|tier_2|tier_3|excluded

class LLMRelevanceScore(BaseModel):
    scores: list[BookmarkScore]

class TagWithRelevance(BaseModel):
    tag: str
    relevance_note: str
    is_relevant: bool

class TagRelevanceResult(BaseModel):
    relevant_tags: list[TagWithRelevance]


class SourceExtract(BaseModel):
    """Extracted content from a single URL."""
    url: str
    title: str
    core_idea: str               # 1–2 sentences
    applicable_pattern: str      # How it applies
    key_detail: str              # Most important specific detail
    limitation: str              # Caveats
    fetch_success: bool = True
    fetch_error: str = ""


class ResearchManifest(BaseModel):
    """Complete Phase 1 output."""
    topic: str
    generated_at: datetime
    tags_queried: list[TagInfo]
    tier_1: list[ScoredBookmark]
    tier_2: list[ScoredBookmark]
    tier_3: list[ScoredBookmark]
    excluded_count: int = 0
    failed_queries: list[str]    # Tags/keywords with no results
    total_cost_usd: float = 0.0


class ResearchSynthesis(BaseModel):
    """Complete Phase 2 output."""
    topic: str
    generated_at: datetime
    sources_processed: int
    sources_skipped: int = 0
    extracts: list[SourceExtract]
    synthesis_text: str = ""     # Overall synthesis markdown
    total_cost_usd: float = 0.0
```

---

## Pinboard API Client (`refine/research/pinboard.py`)

```python
class PinboardClient:
    BASE_URL = "https://api.pinboard.in/v1"

    def __init__(self, token: str) -> None: ...
    async def _request(self, endpoint: str, params: dict | None = None) -> Any: ...
    async def get_tags(self) -> dict[str, int]: ...
    async def get_bookmarks_by_tag(self, tag: str) -> list[PinboardBookmark]: ...
    async def get_all_bookmarks(self) -> list[PinboardBookmark]: ...
    async def close(self) -> None: ...
```

- **Rate limiting**: Track `_last_request_time`. Before each request, `await asyncio.sleep(max(0, 3.0 - delta))`.
- **Timeout**: 30 seconds per request.
- **Auth**: `?auth_token={token}&format=json` query parameter on all requests.
- **Error handling**: Raise `PinboardAPIError` for HTTP errors, `PinboardAuthError` for 401.

---

## Discovery Pipeline (`refine/research/discover.py`)

```python
async def discover_relevant_tags(
    client: PinboardClient, topic: str,
    model_config: ModelConfig, cost_tracker: CostTracker,
) -> list[TagInfo]:
    """Fetch all tags, LLM-filter to relevant ones."""

async def fetch_bookmarks_for_tags(
    client: PinboardClient, tags: list[TagInfo], max_per_tag: int = 50,
) -> list[PinboardBookmark]:
    """Fetch bookmarks per tag, deduplicate by URL."""

async def search_bookmarks_by_keywords(
    client: PinboardClient, all_bookmarks: list[PinboardBookmark],
    keywords: list[str],
) -> list[PinboardBookmark]:
    """Client-side keyword filtering on title/description/tags."""

async def discover(
    client: PinboardClient, topic: str, keywords: list[str],
    model_config: ModelConfig, cost_tracker: CostTracker,
) -> list[PinboardBookmark]:
    """Full discovery pipeline: tags + keywords, deduplicated."""
```

---

## Curation Pipeline (`refine/research/curate.py`)

```python
async def score_bookmarks(
    bookmarks: list[PinboardBookmark], topic: str,
    model_config: ModelConfig, cost_tracker: CostTracker,
    batch_size: int = 20,
) -> list[ScoredBookmark]:
    """LLM-score bookmarks in batches of 20."""

def assign_tiers(scored: list[ScoredBookmark]) -> list[ScoredBookmark]:
    """Assign tiers: >= 0.7 → tier_1, >= 0.4 → tier_2, >= 0.2 → tier_3, else excluded."""

async def curate(
    bookmarks: list[PinboardBookmark], topic: str,
    model_config: ModelConfig, cost_tracker: CostTracker,
    max_tier1: int = 10, max_tier2: int = 15, max_tier3: int = 10,
) -> ResearchManifest:
    """Full curation: score → tier → cap per tier."""
```

---

## Content Extraction (`refine/research/extract.py`)

```python
async def fetch_url_content(
    url: str, client: httpx.AsyncClient, max_content_bytes: int = 500_000,
) -> tuple[str, bool, str]:
    """Fetch URL, strip HTML, return (text, success, error)."""

def _strip_html(html: str) -> str:
    """Strip tags via regex + html.unescape(). No BeautifulSoup dependency."""

async def summarise_source(
    url: str, title: str, content: str, topic: str,
    model_config: ModelConfig, cost_tracker: CostTracker,
) -> SourceExtract:
    """LLM-extract key ideas from a single source."""

async def extract_all(
    manifest: ResearchManifest, topic: str,
    model_config: ModelConfig, cost_tracker: CostTracker,
    tiers: list[RelevanceTier] | None = None, max_sources: int = 25,
) -> list[SourceExtract]:
    """Fetch + summarise all sources. Sequential with 1s delay between URLs."""
```

---

## Synthesis (`refine/research/synthesise.py`)

```python
async def synthesise_research(
    extracts: list[SourceExtract], topic: str,
    model_config: ModelConfig, cost_tracker: CostTracker,
) -> str:
    """LLM-generate overall synthesis: recurring patterns, recommended stack,
    open questions, design implications."""
```

---

## CLI Subcommand (`refine/research/cli.py`)

```bash
refine research TOPIC [OPTIONS]

Options:
  --phase TEXT           Phase to run: discover, extract, both (default: both)
  --tag TEXT             Specific Pinboard tags (repeatable, skips auto-discovery)
  --keyword/-k TEXT      Additional search keywords (repeatable)
  --manifest PATH        Use existing manifest (skip Phase 1)
  --max-sources INT      Max sources for Phase 2 (default: 25)
  --include-tier3        Include Tier 3 in extraction
  --output-dir/-o PATH   Output directory (default: output/)
  --model/-m TEXT        Override LLM model
  --max-budget-usd FLOAT Max spend (default: 2.00)
  --verbose/-v           Detailed progress
  --quiet/-q             Suppress progress
```

**Outputs:**
- `{output_dir}/research-manifest.md` — Phase 1 curated bookmark list
- `{output_dir}/research-manifest.json` — Phase 1 structured data (for Phase 2 re-entry)
- `{output_dir}/research-synthesis.md` — Phase 2 extracts + synthesis

---

## CLI Registration (change to `refine/cli.py`)

```python
from refine.research.cli import research_app
app.add_typer(research_app, name="research")
```

Two lines. No other changes to existing files beyond config.py (1 line) and errors.py (~20 lines).

---

## Execution Flow

### Phase 1: Discover + Curate

1. Load `PINBOARD_TOKEN` from settings → fail fast if missing
2. Create `PinboardClient(token)`
3. If `--tag` flags provided → use directly. Otherwise → `discover_relevant_tags()` (LLM call)
4. `fetch_bookmarks_for_tags()` — one API call per tag (rate limited)
5. If `--keyword` flags → `search_bookmarks_by_keywords()` on full bookmark set
6. Deduplicate by URL
7. `score_bookmarks()` — LLM scoring in batches of 20
8. `assign_tiers()` — threshold-based bucketing
9. Build `ResearchManifest`
10. Write `research-manifest.md` + `research-manifest.json`

### Phase 2: Extract + Synthesise

1. Load manifest from Phase 1 or `--manifest` flag (reads JSON)
2. Collect URLs from tier_1 + tier_2 (+ tier_3 if `--include-tier3`)
3. For each URL (sequential, 1s delay):
   - `fetch_url_content()` — HTTP GET, strip HTML
   - `summarise_source()` — LLM structured extraction
4. `synthesise_research()` — LLM text generation
5. Write `research-synthesis.md`

---

## Cost Estimate

| Operation | Count | Model | Est. cost |
|---|---|---|---|
| Tag relevance scoring | 1 call | haiku | $0.01 |
| Bookmark scoring | 2 calls (40 bookmarks) | haiku | $0.02 |
| Source extraction | 20 calls | haiku | $0.08 |
| Synthesis | 1 call | haiku | $0.02 |
| **Total** | **~24 calls** | | **~$0.13** |

Well within the $2.00 default budget. Sonnet would cost ~5x more.

---

## Test Strategy

All tests mock HTTP and LLM calls — no network, no tokens needed for CI.

| Test file | What it covers |
|---|---|
| `test_pinboard.py` | API client: rate limiting, error handling, response parsing |
| `test_models_research.py` | Model validation, properties, serialisation |
| `test_discover.py` | Tag filtering, keyword search, deduplication |
| `test_curate.py` | Batch scoring, tier assignment, per-tier caps |
| `test_extract.py` | HTML stripping, URL fetching, graceful failure |
| `test_render.py` | Markdown output matches expected structure |

Integration test (optional, `@pytest.mark.integration`): skip unless `PINBOARD_TOKEN` is set.

---

## Build Order

| Step | File(s) | Dependencies |
|---|---|---|
| 1 | `refine/research/models.py` | None (pure Pydantic) |
| 2 | `refine/errors.py` additions | None |
| 3 | `refine/config.py` addition | None |
| 4 | `refine/research/pinboard.py` | models, errors |
| 5 | `refine/research/prompts.py` | None |
| 6 | `refine/research/discover.py` | pinboard, models, prompts, llm.py |
| 7 | `refine/research/curate.py` | models, prompts, llm.py |
| 8 | `refine/research/extract.py` | models, prompts, llm.py |
| 9 | `refine/research/synthesise.py` | models, prompts, llm.py |
| 10 | `refine/research/render.py` | models |
| 11 | `refine/research/cli.py` | all of the above |
| 12 | `refine/cli.py` registration | research/cli.py |
| 13 | `pyproject.toml` | httpx dependency |
| 14 | Tests | all of the above |
| 15 | `README.md` + `CLAUDE.md` updates | — |

Build bottom-up, test each layer before proceeding.

---

## Potential Issues and Mitigations

| Issue | Mitigation |
|---|---|
| Pinboard rate limit (1 req/3s) makes discovery slow with many tags | Show progress bar with ETA. 30 tags ≈ 90s. |
| Large bookmark collections exceed LLM context for scoring | Batch at 20 per call. ~100 tokens per bookmark = ~2000 tokens per batch. |
| JS-heavy URLs return no useful content | `fetch_success=False`, skip gracefully, note in synthesis. |
| Manifest re-parsing is fragile if markdown is edited | Write `.json` alongside `.md`. Phase 2 reads JSON. |
| Typer subcommand vs existing positional `PROMPT` arg | Typer resolves subcommands before positional args. `refine research "topic"` routes correctly. |

---

## Example Usage

```bash
# Full pipeline
refine research "Monetisation strategies for two-sided marketplaces"

# Phase 1 only
refine research "AI code editors" --phase discover

# Phase 2 from existing manifest
refine research "AI code editors" --phase extract --manifest output/research-manifest.json

# With specific tags and keywords
refine research "CLI tool design" --tag cli --tag tools -k "developer experience" -k "terminal UX"

# Then feed into the main refine command
refine "Design a CLI tool for LLM orchestration" \
  --input output/research-synthesis.md \
  --tier thorough -o output/design.md
```
