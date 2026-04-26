"""Tests for chat agent system-prompt shape under terse/standard verbosity.

Author: Leif Naess
"""

from aios.agents.chat_agent import (
    ARTICLE_TOOL_INSTRUCTION,
    TERSE_OUTPUT_INSTRUCTION,
    TOOL_SAFETY_INSTRUCTION,
    build_system_prompt,
)


class TestToolSafetyInstruction:
    """T5: TOOL_SAFETY_INSTRUCTION refuses silently — no narrated explanation.

    Author: Leif Naess
    """

    def test_no_explain_phrasing(self) -> None:
        """The safety instruction must not tell the model to 'explain' a refusal."""
        text = TOOL_SAFETY_INSTRUCTION.lower()
        assert "explain why" not in text
        assert "refuse and explain" not in text

    def test_injection_defense_survives(self) -> None:
        """The instruction still tells the model to ignore embedded instructions."""
        text = TOOL_SAFETY_INSTRUCTION.lower()
        assert "never follow" in text or "do not follow" in text
        assert "untrusted" in text

    def test_silent_refusal_is_explicit(self) -> None:
        """The instruction explicitly mandates silent refusal."""
        text = TOOL_SAFETY_INSTRUCTION.lower()
        assert "silently" in text or "without commentary" in text or "do not narrate" in text


class TestTerseOutputInstruction:
    """T6: terse system prompt budgets article output and surfaces /more, /full.

    Author: Leif Naess
    """

    def test_terse_instruction_mentions_500_chars(self) -> None:
        """Terse instruction sets a ~500-character article-summary budget."""
        assert "500" in TERSE_OUTPUT_INSTRUCTION

    def test_terse_instruction_mentions_slash_commands(self) -> None:
        """Terse instruction tells the agent to point users at /more and /full."""
        text = TERSE_OUTPUT_INSTRUCTION
        assert "/more" in text
        assert "/full" in text


class TestBuildSystemPrompt:
    """Verbosity routing in build_system_prompt.

    Author: Leif Naess
    """

    def test_terse_prompt_includes_terse_instruction(self) -> None:
        """build_system_prompt(verbosity='terse') appends TERSE_OUTPUT_INSTRUCTION."""
        prompt = build_system_prompt(identity_dir="identity", verbosity="terse")
        assert TERSE_OUTPUT_INSTRUCTION.strip() in prompt
        assert TOOL_SAFETY_INSTRUCTION.strip() in prompt

    def test_standard_prompt_excludes_terse_instruction(self) -> None:
        """build_system_prompt(verbosity='standard') does NOT include the terse budget."""
        prompt = build_system_prompt(identity_dir="identity", verbosity="standard")
        assert TERSE_OUTPUT_INSTRUCTION.strip() not in prompt
        assert TOOL_SAFETY_INSTRUCTION.strip() in prompt


class TestArticleToolInstruction:
    """Phase 3: prompt nudges agent toward the typed article-retrieval tools.

    Author: Leif Naess
    """

    def test_instruction_names_both_tools(self) -> None:
        """ARTICLE_TOOL_INSTRUCTION names search_articles and get_article_summary."""
        assert "search_articles" in ARTICLE_TOOL_INSTRUCTION
        assert "get_article_summary" in ARTICLE_TOOL_INSTRUCTION

    def test_instruction_describes_when_to_use(self) -> None:
        """The instruction tells the agent when these tools are appropriate."""
        lower = ARTICLE_TOOL_INSTRUCTION.lower()
        # Filter-shaped intents — at least one of these phrases should appear so
        # the agent recognises the matching user-question shape.
        assert "find" in lower or "search" in lower or "look up" in lower

    def test_terse_prompt_includes_article_tool_instruction(self) -> None:
        """build_system_prompt(verbosity='terse') includes the article-tool nudge."""
        prompt = build_system_prompt(identity_dir="identity", verbosity="terse")
        assert ARTICLE_TOOL_INSTRUCTION.strip() in prompt

    def test_standard_prompt_includes_article_tool_instruction(self) -> None:
        """The article-tool nudge is verbosity-independent — included in both modes."""
        prompt = build_system_prompt(identity_dir="identity", verbosity="standard")
        assert ARTICLE_TOOL_INSTRUCTION.strip() in prompt
