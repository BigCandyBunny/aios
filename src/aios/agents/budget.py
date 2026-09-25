"""Token budget tracking and cost enforcement for agents.

Author: Leif Naess
"""

import logging
from dataclasses import dataclass, field

from pydantic_ai.usage import UsageLimits

logger = logging.getLogger(__name__)

# Pricing per million tokens. OpenRouter rates are the z.ai first-party list price
# (verified against https://openrouter.ai/api/v1/models, 2026-08-12).
MODEL_PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-4-6": {"input": 3.0, "output": 15.0},
    "claude-opus-4-8": {"input": 5.0, "output": 25.0},
    "z-ai/glm-5.2": {"input": 0.50, "output": 3.15},
    "z-ai/glm-5.1": {"input": 1.40, "output": 4.40},
    "z-ai/glm-4.7": {"input": 0.40, "output": 1.75},
}

DEFAULT_BUDGET_USD = 5.0

# Output cap per model call, for both agents. Unset, OpenRouter reserves the
# model default (131072) against the balance, so a one-line reply failed with
# 402 at any balance under a few dollars (2026-09-23..25). 16384 keeps
# truncation rare -- glm-5.2 may spend part of it reasoning -- while reserving
# an eighth of the default.
AGENT_MAX_TOKENS = 16384

SOFT_CAP_RATIO = 0.8


@dataclass
class UsageRecord:
    """Token usage from a single API call.

    Author: Leif Naess
    """

    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class BudgetTracker:
    """Track cumulative token usage and enforce cost caps.

    Author: Leif Naess
    """

    budget_usd: float = DEFAULT_BUDGET_USD
    model: str = "claude-opus-4-8"
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    call_count: int = 0
    _exceeded: bool = field(default=False, init=False)

    @property
    def cost_usd(self) -> float:
        """Calculate current cumulative cost in USD.

        Author: Leif Naess
        """
        pricing = MODEL_PRICING.get(self.model, {"input": 15.0, "output": 75.0})
        input_cost = (self.total_input_tokens / 1_000_000) * pricing["input"]
        output_cost = (self.total_output_tokens / 1_000_000) * pricing["output"]
        return input_cost + output_cost

    @property
    def remaining_usd(self) -> float:
        """Calculate remaining budget in USD.

        Author: Leif Naess
        """
        return max(0.0, self.budget_usd - self.cost_usd)

    @property
    def at_soft_cap(self) -> bool:
        """Check if spending has reached the soft cap (80% of budget).

        Author: Leif Naess
        """
        return self.cost_usd >= self.budget_usd * SOFT_CAP_RATIO

    @property
    def at_hard_cap(self) -> bool:
        """Check if spending has reached or exceeded the hard cap.

        Author: Leif Naess
        """
        return self.cost_usd >= self.budget_usd

    def record_usage(self, usage: UsageRecord) -> None:
        """Record token usage from an API call.

        Author: Leif Naess
        """
        self.total_input_tokens += usage.input_tokens
        self.total_output_tokens += usage.output_tokens
        self.call_count += 1

        if self.at_hard_cap and not self._exceeded:
            self._exceeded = True
            logger.warning(
                "Budget hard cap reached: $%.4f / $%.2f (%d calls)",
                self.cost_usd,
                self.budget_usd,
                self.call_count,
            )
        elif self.at_soft_cap:
            logger.info(
                "Budget soft cap reached: $%.4f / $%.2f (%d calls)",
                self.cost_usd,
                self.budget_usd,
                self.call_count,
            )

    def check_budget(self) -> None:
        """Raise if hard cap has been reached.

        Author: Leif Naess
        """
        if self.at_hard_cap:
            raise BudgetExceededError(
                f"Budget exceeded: ${self.cost_usd:.4f} / ${self.budget_usd:.2f} "
                f"after {self.call_count} calls"
            )

    def soft_cap_instruction(self) -> str:
        """Return instruction to append to system prompt when at soft cap.

        Author: Leif Naess
        """
        return (
            f"\n\nIMPORTANT: You have used ${self.cost_usd:.4f} of your "
            f"${self.budget_usd:.2f} budget. Please wrap up your current work "
            f"and provide your final answer. Remaining budget: ${self.remaining_usd:.4f}."
        )


def budget_to_usage_limits(budget_usd: float, model: str) -> UsageLimits:
    """Convert a dollar budget to pydantic-ai UsageLimits for mid-run enforcement.

    Uses output token pricing (the more expensive direction) for a conservative
    estimate. This ensures the agent is stopped before exceeding the budget.

    Author: Leif Naess
    """
    pricing = MODEL_PRICING.get(model, {"input": 15.0, "output": 75.0})
    output_price_per_token = pricing["output"] / 1_000_000
    max_output_tokens = (
        int(budget_usd / output_price_per_token) if output_price_per_token > 0 else 100_000
    )
    return UsageLimits(
        output_tokens_limit=max_output_tokens,
        request_limit=100,
    )


class BudgetExceededError(Exception):
    """Raised when an agent's budget hard cap is exceeded.

    Author: Leif Naess
    """
