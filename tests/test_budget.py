"""Tests for budget tracker.

Author: Leif Naess
"""

import pytest

from aios.agents.budget import (
    BudgetExceededError,
    BudgetTracker,
    UsageRecord,
    budget_to_usage_limits,
)


class TestBudgetTracker:
    """Tests for the BudgetTracker.

    Author: Leif Naess
    """

    def test_initial_state(self) -> None:
        """Fresh tracker has zero cost and full budget."""
        tracker = BudgetTracker(budget_usd=5.0)

        assert tracker.cost_usd == 0.0
        assert tracker.remaining_usd == 5.0
        assert tracker.at_soft_cap is False
        assert tracker.at_hard_cap is False

    def test_record_usage(self) -> None:
        """Recording usage updates token counts and call count."""
        tracker = BudgetTracker()
        tracker.record_usage(UsageRecord(input_tokens=1000, output_tokens=500))

        assert tracker.total_input_tokens == 1000
        assert tracker.total_output_tokens == 500
        assert tracker.call_count == 1

    def test_cost_calculation_opus(self) -> None:
        """Cost calculation uses Opus pricing correctly."""
        tracker = BudgetTracker(model="claude-opus-4-20250514")
        # 1M input tokens at $15/M = $15, 1M output at $75/M = $75
        tracker.record_usage(UsageRecord(input_tokens=1_000_000, output_tokens=1_000_000))

        assert tracker.cost_usd == pytest.approx(90.0)

    def test_cost_calculation_sonnet(self) -> None:
        """Cost calculation uses Sonnet pricing correctly."""
        tracker = BudgetTracker(model="claude-sonnet-4-20250514")
        # 1M input at $3/M = $3, 1M output at $15/M = $15
        tracker.record_usage(UsageRecord(input_tokens=1_000_000, output_tokens=1_000_000))

        assert tracker.cost_usd == pytest.approx(18.0)

    def test_soft_cap_at_80_percent(self) -> None:
        """Soft cap triggers at 80% of budget."""
        tracker = BudgetTracker(budget_usd=1.0, model="claude-opus-4-20250514")
        # $0.80 cost: need input tokens that cost $0.80 at $15/M
        # 0.80 / 15 * 1M = 53333 input tokens
        tracker.record_usage(UsageRecord(input_tokens=53334, output_tokens=0))

        assert tracker.at_soft_cap is True
        assert tracker.at_hard_cap is False

    def test_hard_cap_at_100_percent(self) -> None:
        """Hard cap triggers at 100% of budget."""
        tracker = BudgetTracker(budget_usd=0.01, model="claude-opus-4-20250514")
        tracker.record_usage(UsageRecord(input_tokens=10000, output_tokens=10000))

        assert tracker.at_hard_cap is True

    def test_check_budget_raises_at_hard_cap(self) -> None:
        """check_budget raises BudgetExceededError at hard cap."""
        tracker = BudgetTracker(budget_usd=0.01, model="claude-opus-4-20250514")
        tracker.record_usage(UsageRecord(input_tokens=10000, output_tokens=10000))

        with pytest.raises(BudgetExceededError, match="Budget exceeded"):
            tracker.check_budget()

    def test_check_budget_ok_under_cap(self) -> None:
        """check_budget passes when under budget."""
        tracker = BudgetTracker(budget_usd=100.0)
        tracker.record_usage(UsageRecord(input_tokens=100, output_tokens=100))

        tracker.check_budget()  # should not raise

    def test_soft_cap_instruction(self) -> None:
        """Soft cap instruction includes budget details."""
        tracker = BudgetTracker(budget_usd=5.0)
        tracker.record_usage(UsageRecord(input_tokens=100000, output_tokens=50000))

        instruction = tracker.soft_cap_instruction()

        assert "$5.00" in instruction
        assert "wrap up" in instruction.lower()

    def test_remaining_never_negative(self) -> None:
        """Remaining budget floors at zero."""
        tracker = BudgetTracker(budget_usd=0.001, model="claude-opus-4-20250514")
        tracker.record_usage(UsageRecord(input_tokens=1_000_000, output_tokens=1_000_000))

        assert tracker.remaining_usd == 0.0

    def test_cumulative_usage(self) -> None:
        """Multiple record_usage calls accumulate."""
        tracker = BudgetTracker()
        tracker.record_usage(UsageRecord(input_tokens=500, output_tokens=200))
        tracker.record_usage(UsageRecord(input_tokens=300, output_tokens=100))

        assert tracker.total_input_tokens == 800
        assert tracker.total_output_tokens == 300
        assert tracker.call_count == 2


class TestBudgetToUsageLimits:
    """Tests for budget-to-UsageLimits conversion.

    Author: Leif Naess
    """

    def test_opus_budget_converts_to_output_limit(self) -> None:
        """$5 Opus budget yields output tokens based on $75/M pricing."""
        limits = budget_to_usage_limits(5.0, "claude-opus-4-20250514")

        # $5 / ($75 / 1M) = 66,666 tokens
        assert limits.output_tokens_limit == 66_666
        assert limits.request_limit == 100

    def test_sonnet_budget_allows_more_tokens(self) -> None:
        """Sonnet at $15/M output is cheaper, so more tokens allowed."""
        limits = budget_to_usage_limits(5.0, "claude-sonnet-4-20250514")

        # $5 / ($15 / 1M) = 333,333 tokens
        assert limits.output_tokens_limit == 333_333

    def test_zero_budget_yields_zero_tokens(self) -> None:
        """Zero budget produces zero output tokens."""
        limits = budget_to_usage_limits(0.0, "claude-opus-4-20250514")

        assert limits.output_tokens_limit == 0

    def test_unknown_model_uses_opus_pricing(self) -> None:
        """Unknown models fall back to Opus pricing (most expensive)."""
        limits = budget_to_usage_limits(5.0, "unknown-model")

        assert limits.output_tokens_limit == 66_666
