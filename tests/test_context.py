"""Tests for context window management."""

from __future__ import annotations

import pytest

from refine.engine.context import ContextManager, estimate_tokens


class TestEstimateTokens:
    def test_empty_string(self):
        assert estimate_tokens("") == 0

    def test_known_text(self):
        tokens = estimate_tokens("Hello, world!")
        assert tokens > 0
        assert tokens < 10  # should be ~4 tokens

    def test_longer_text(self):
        short = estimate_tokens("Hello")
        long = estimate_tokens("Hello " * 100)
        assert long > short


class TestContextManager:
    def test_initial_state(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        assert cm.get_current_output() == ""
        assert cm.estimate_current_tokens() == 0

    def test_set_fixed_context(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        cm.set_fixed_context("test prompt", "file content", "decomposition")
        tokens = cm.estimate_current_tokens()
        assert tokens > 0

    def test_update_sub_task_replaces(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        cm.update_sub_task_output("task1", "version 1")
        output1 = cm.get_current_output()
        assert "version 1" in output1

        cm.update_sub_task_output("task1", "version 2")
        output2 = cm.get_current_output()
        assert "version 2" in output2
        assert "version 1" not in output2

    def test_multiple_sub_tasks(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        cm.update_sub_task_output("task1", "output 1")
        cm.update_sub_task_output("task2", "output 2")
        output = cm.get_current_output()
        assert "task1" in output
        assert "task2" in output
        assert "output 1" in output
        assert "output 2" in output

    def test_evaluation_replaces(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        cm.update_evaluation("eval 1")
        cm.update_evaluation("eval 2")
        assert cm.get_latest_evaluation() == "eval 2"

    def test_needs_compaction(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        # Context limit is 200k for sonnet. Very unlikely to need compaction
        # with small test data
        assert cm.needs_compaction() is False

    def test_prioritised_truncation(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        # Add large outputs
        cm.update_sub_task_output("task1", "x" * 10000)
        cm.update_sub_task_output("task2", "y" * 5000)

        before = cm.estimate_current_tokens()
        cm.prioritised_truncation(target_tokens=100)
        after = cm.estimate_current_tokens()
        assert after < before

    def test_get_sub_task_outputs_returns_copy(self):
        cm = ContextManager(model="claude-sonnet-4-6")
        cm.update_sub_task_output("task1", "output")
        outputs = cm.get_sub_task_outputs()
        outputs["task2"] = "new"
        assert "task2" not in cm.get_sub_task_outputs()
