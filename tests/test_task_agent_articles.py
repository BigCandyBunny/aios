"""Slice 4 — task agent gets the same article-retrieval tools as the chat agent.

Tests the task agent's system-prompt assembly. The tool wrappers
themselves are 1-line forwards to ``article_lookup`` helpers already
covered by ``test_chat_agent_articles.py``.

Author: Leif Naess
"""

from aios.agents.chat_agent import ARTICLE_TOOL_INSTRUCTION
from aios.agents.task_agent import TASK_SAFETY_INSTRUCTION, build_task_system_prompt


class TestBuildTaskSystemPrompt:
    """build_task_system_prompt composes identity + safety + article-tool nudge.

    Author: Leif Naess
    """

    def test_includes_article_tool_instruction(self) -> None:
        """The task agent's system prompt names the typed article tools."""
        prompt = build_task_system_prompt(identity_dir="identity", budget_usd=5.0)
        assert ARTICLE_TOOL_INSTRUCTION.strip() in prompt

    def test_still_includes_safety_rules(self) -> None:
        """Adding the article instruction must not displace safety rules."""
        prompt = build_task_system_prompt(identity_dir="identity", budget_usd=5.0)
        assert TASK_SAFETY_INSTRUCTION.strip() in prompt

    def test_budget_appears_in_prompt(self) -> None:
        """Budget figure is interpolated into the prompt body."""
        prompt = build_task_system_prompt(identity_dir="identity", budget_usd=2.50)
        assert "$2.50" in prompt
