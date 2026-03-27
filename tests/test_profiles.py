"""Tests for profile loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from refine.models.profile import (
    AxisDefinition,
    ProfileConfig,
    QualityTier,
    load_profile,
)


FIXTURES_DIR = Path(__file__).parent / "fixtures"


class TestAxisDefinition:
    def test_valid_axis(self):
        axis = AxisDefinition(
            description="Test",
            levels={1: "Bad", 2: "OK", 3: "Good", 4: "Great"},
            target=3,
            weight=1.0,
        )
        assert axis.target == 3

    def test_missing_level_raises(self):
        with pytest.raises(ValueError, match="levels 1-4"):
            AxisDefinition(
                description="Test",
                levels={1: "Bad", 2: "OK", 3: "Good"},  # missing 4
                target=3,
            )

    def test_target_out_of_range(self):
        with pytest.raises(ValueError):
            AxisDefinition(
                description="Test",
                levels={1: "Bad", 2: "OK", 3: "Good", 4: "Great"},
                target=5,  # out of range
            )

    def test_zero_weight_invalid(self):
        with pytest.raises(ValueError):
            AxisDefinition(
                description="Test",
                levels={1: "Bad", 2: "OK", 3: "Good", 4: "Great"},
                target=3,
                weight=0.0,
            )


class TestProfileConfig:
    def test_no_hard_fail_axis_raises(self):
        with pytest.raises(ValueError, match="hard-fail"):
            ProfileConfig(
                name="test",
                description="Test",
                axes={
                    "coverage": AxisDefinition(
                        description="Test",
                        levels={1: "a", 2: "b", 3: "c", 4: "d"},
                        target=3,
                        hard_fail=False,
                    ),
                },
                decomposition={"strategy": "question_tree"},
                loop={},
                models={
                    "generation": {"provider": "anthropic", "model": "claude-sonnet-4-6"},
                    "evaluation": {"provider": "anthropic", "model": "claude-haiku-4-5"},
                    "synthesis": {"provider": "anthropic", "model": "claude-sonnet-4-6"},
                },
                budget={},
            )

    def test_tier_budget_scaling(self):
        profile = ProfileConfig(
            name="test",
            description="Test",
            axes={
                "quality": AxisDefinition(
                    description="Test",
                    levels={1: "a", 2: "b", 3: "c", 4: "d"},
                    target=3,
                    hard_fail=True,
                ),
            },
            decomposition={"strategy": "question_tree"},
            loop={},
            models={
                "generation": {"provider": "anthropic", "model": "claude-sonnet-4-6"},
                "evaluation": {"provider": "anthropic", "model": "claude-haiku-4-5"},
                "synthesis": {"provider": "anthropic", "model": "claude-sonnet-4-6"},
            },
            budget={"max_per_loop_usd": 3.00},
        )
        assert profile.get_budget(QualityTier.QUICK) == pytest.approx(1.50)
        assert profile.get_budget(QualityTier.STANDARD) == pytest.approx(3.00)
        assert profile.get_budget(QualityTier.THOROUGH) == pytest.approx(6.00)


class TestLoadProfile:
    def test_load_deep_research(self):
        """Test that the shipped deep-research profile loads and validates."""
        # Resolve relative to the refine package
        profile_dir = Path(__file__).parent.parent / "refine" / "profiles" / "deep-research"
        if not profile_dir.exists():
            pytest.skip("deep-research profile not found at expected path")

        profile = load_profile(profile_dir)
        assert profile.name == "deep-research"
        assert len(profile.axes) == 5
        assert any(a.hard_fail for a in profile.axes.values())
        assert profile.axes["evidence_quality"].hard_fail is True

    def test_missing_yaml_raises(self, tmp_path):
        with pytest.raises(ValueError, match="Missing profile.yaml"):
            load_profile(tmp_path)

    def test_missing_template_raises(self, tmp_path):
        # Create a valid YAML but no template files
        yaml_data = {
            "name": "test",
            "description": "Test",
            "axes": {
                "quality": {
                    "description": "Test",
                    "levels": {1: "a", 2: "b", 3: "c", 4: "d"},
                    "target": 3,
                    "hard_fail": True,
                },
            },
            "decomposition": {"strategy": "question_tree"},
            "loop": {},
            "models": {
                "generation": {"provider": "anthropic", "model": "claude-sonnet-4-6"},
                "evaluation": {"provider": "anthropic", "model": "claude-haiku-4-5"},
                "synthesis": {"provider": "anthropic", "model": "claude-sonnet-4-6"},
            },
            "budget": {},
        }
        yaml_path = tmp_path / "profile.yaml"
        yaml_path.write_text(yaml.dump(yaml_data))

        with pytest.raises(ValueError, match="Missing template"):
            load_profile(tmp_path)
