"""Integration tests for the core loop with mocked LLM responses.

These tests verify that the loop engine correctly sequences phases,
respects termination conditions, and handles edge cases — without
incurring API costs.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from refine.engine.loop import LoopResult, format_output_metadata, run_loop
from refine.models.decomposition import DecompositionResult, SubTask
from refine.models.evaluation import AxisEvaluation, EvaluationResult
from refine.models.profile import QualityTier, load_profile
from refine.models.trace import LLMCallRecord, RunTrace, TerminationReason


PROFILE_DIR = Path(__file__).parent.parent / "refine" / "profiles" / "deep-research"


def _mock_decomposition() -> DecompositionResult:
    return DecompositionResult(
        summary="Analysis of test topic",
        sub_tasks=[
            SubTask(
                id="background",
                title="Background Research",
                description="Establish the foundational context",
                dependencies=[],
                order=1,
            ),
            SubTask(
                id="analysis",
                title="Core Analysis",
                description="Analyse the main question",
                dependencies=["background"],
                order=2,
            ),
        ],
        scope_notes="Focused on current state only",
    )


def _mock_call_record() -> LLMCallRecord:
    return LLMCallRecord(
        phase="test",
        model="claude-sonnet-4-6",
        provider="anthropic",
        input_tokens=100,
        output_tokens=50,
        cost_usd=0.001,
        duration_seconds=0.5,
    )


def _mock_evaluation_all_pass() -> EvaluationResult:
    return EvaluationResult(
        axes=[
            AxisEvaluation(axis="coverage", score=3, target=3, passed=True, feedback="Good", evidence="Section 1"),
            AxisEvaluation(axis="evidence_quality", score=3, target=3, passed=True, feedback="Good", evidence="Section 2"),
            AxisEvaluation(axis="coherence", score=3, target=3, passed=True, feedback="Good", evidence="Section 3"),
            AxisEvaluation(axis="depth", score=2, target=2, passed=True, feedback="OK", evidence="Section 4"),
            AxisEvaluation(axis="actionability", score=2, target=2, passed=True, feedback="OK", evidence="Section 5"),
        ],
        all_passed=True,
        hard_fail_passed=True,
        priority_refinement="None needed",
        overall_feedback="All axes meet targets",
    )


def _mock_evaluation_partial() -> EvaluationResult:
    return EvaluationResult(
        axes=[
            AxisEvaluation(axis="coverage", score=2, target=3, passed=False, feedback="Gaps in section 2", evidence="Missing competitor X"),
            AxisEvaluation(axis="evidence_quality", score=2, target=3, passed=False, feedback="Needs sources", evidence="Paragraph 3 unsupported"),
            AxisEvaluation(axis="coherence", score=3, target=3, passed=True, feedback="Good", evidence="Logical flow"),
            AxisEvaluation(axis="depth", score=1, target=2, passed=False, feedback="Surface only", evidence="Section 1"),
            AxisEvaluation(axis="actionability", score=2, target=2, passed=True, feedback="OK", evidence="Recommendations present"),
        ],
        all_passed=False,
        hard_fail_passed=False,
        priority_refinement="evidence_quality — hard-fail axis not met",
        overall_feedback="Coverage and evidence need significant improvement",
    )


class TestFormatOutputMetadata:
    def test_produces_html_comment(self):
        trace = RunTrace(
            run_id="abc123",
            started_at="2026-03-26T14:00:00",
            profile="deep-research",
            tier="standard",
            prompt="test",
            termination_reason=TerminationReason.QUALITY_THRESHOLD_REACHED,
            total_cost_usd=0.78,
            total_duration_seconds=8.1,
            axes_final={"coverage": 3, "evidence_quality": 3},
            axes_targets={"coverage": 3, "evidence_quality": 3},
        )
        metadata = format_output_metadata(trace)
        assert metadata.startswith("<!-- refine-metadata")
        assert metadata.endswith("-->")
        assert "profile: deep-research" in metadata
        assert "cost_usd: 0.78" in metadata


@pytest.mark.asyncio
class TestLoopIntegration:
    async def test_single_iteration_all_pass(self):
        """Loop should stop after 1 iteration if all axes pass."""
        if not PROFILE_DIR.exists():
            pytest.skip("deep-research profile not found")

        profile = load_profile(PROFILE_DIR)

        with (
            patch("refine.engine.loop.decompose") as mock_decompose,
            patch("refine.engine.loop.generate_sub_task") as mock_generate,
            patch("refine.engine.loop.evaluate") as mock_evaluate,
            patch("refine.engine.loop.synthesise") as mock_synthesise,
        ):
            mock_decompose.return_value = (_mock_decomposition(), _mock_call_record())
            mock_generate.return_value = ("Generated content for sub-task.", _mock_call_record())
            mock_evaluate.return_value = (_mock_evaluation_all_pass(), _mock_call_record())
            mock_synthesise.return_value = ("# Final Synthesis\n\nComplete output.", _mock_call_record())

            result = await run_loop(
                prompt="Test prompt",
                file_content="",
                profile=profile,
                profile_dir=PROFILE_DIR,
                tier=QualityTier.STANDARD,
                force=True,
            )

            assert result.iterations_completed == 1
            assert result.termination_reason == "quality_threshold_reached"
            assert "Final Synthesis" in result.output
            assert result.trace is not None
            assert result.trace.total_cost_usd >= 0

    async def test_multi_iteration_then_pass(self):
        """Loop should refine until axes pass."""
        if not PROFILE_DIR.exists():
            pytest.skip("deep-research profile not found")

        profile = load_profile(PROFILE_DIR)

        call_count = {"evaluate": 0}

        async def mock_evaluate_progressive(*args, **kwargs):
            call_count["evaluate"] += 1
            if call_count["evaluate"] >= 2:
                return (_mock_evaluation_all_pass(), _mock_call_record())
            return (_mock_evaluation_partial(), _mock_call_record())

        with (
            patch("refine.engine.loop.decompose") as mock_decompose,
            patch("refine.engine.loop.generate_sub_task") as mock_generate,
            patch("refine.engine.loop.refine_sub_task") as mock_refine,
            patch("refine.engine.loop.evaluate", side_effect=mock_evaluate_progressive),
            patch("refine.engine.loop.synthesise") as mock_synthesise,
        ):
            mock_decompose.return_value = (_mock_decomposition(), _mock_call_record())
            mock_generate.return_value = ("Initial content.", _mock_call_record())
            mock_refine.return_value = ("Refined content.", _mock_call_record())
            mock_synthesise.return_value = ("# Final Output", _mock_call_record())

            result = await run_loop(
                prompt="Test prompt",
                file_content="",
                profile=profile,
                profile_dir=PROFILE_DIR,
                tier=QualityTier.STANDARD,
                force=True,
            )

            assert result.iterations_completed == 2
            assert result.termination_reason == "quality_threshold_reached"
