"""Tests for chat agent system-prompt shape under terse/standard verbosity.

Author: Leif Naess
"""

from aios.agents.chat_agent import (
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
