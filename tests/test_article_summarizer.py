"""Tests for article summarizer service.

Author: Leif Naess
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from aios.services.article_summarizer import (
    SYSTEM_PROMPT,
    batch_summarize,
    build_user_prompt,
    parse_llm_response,
    resolve_tag,
    summarize_article,
)


class TestResolveTag:
    """Tests for tag resolution.

    Author: Leif Naess
    """

    def test_exact_match(self) -> None:
        """Exact tag name is returned as-is."""
        assert resolve_tag("ai-ml") == "ai-ml"
        assert resolve_tag("engineering") == "engineering"
        assert resolve_tag("other") == "other"

    def test_alias_match(self) -> None:
        """Known aliases resolve to canonical tags."""
        assert resolve_tag("machine-learning") == "ai-ml"
        assert resolve_tag("deep-learning") == "ai-ml"
        assert resolve_tag("programming") == "engineering"
        assert resolve_tag("cybersecurity") == "security"
        assert resolve_tag("startups") == "business-strategy"

    def test_case_insensitive(self) -> None:
        """Tag matching is case-insensitive."""
        assert resolve_tag("AI-ML") == "ai-ml"
        assert resolve_tag("Engineering") == "engineering"

    def test_strips_whitespace(self) -> None:
        """Whitespace is stripped."""
        assert resolve_tag("  ai-ml  ") == "ai-ml"

    def test_strips_quotes(self) -> None:
        """Quotes around tag are stripped."""
        assert resolve_tag('"ai-ml"') == "ai-ml"
        assert resolve_tag("'engineering'") == "engineering"

    def test_strips_prefix(self) -> None:
        """Common LLM prefixes are stripped."""
        assert resolve_tag("tag: ai-ml") == "ai-ml"
        assert resolve_tag("Category: security") == "security"

    def test_unknown_defaults_to_other(self) -> None:
        """Unknown tags default to 'other'."""
        assert resolve_tag("quantum-physics") == "other"
        assert resolve_tag("random-nonsense") == "other"
        assert resolve_tag("") == "other"


class TestParseLlmResponse:
    """Tests for LLM response parsing.

    Author: Leif Naess
    """

    def test_perfect_response(self) -> None:
        """A compliant 5-line response parses correctly."""
        response = (
            "PostgreSQL pgvector: Semantic Search Without a Vector DB\n"
            "Type: Technical tutorial on embedding storage\n"
            "Solves: Eliminates need for dedicated vector databases\n"
            "Takeaway: pgvector matches Pinecone at small scale\n"
            "ai-ml"
        )
        result = parse_llm_response(response)
        assert result.success
        assert result.header == "PostgreSQL pgvector: Semantic Search Without a Vector DB"
        assert "Technical tutorial" in result.abstract_line1
        assert "Eliminates" in result.abstract_line2
        assert "pgvector" in result.abstract_line3
        assert result.primary_tag == "ai-ml"

    def test_with_code_fences(self) -> None:
        """Code fences wrapping the response are stripped."""
        response = (
            "```\nTitle Here\nType: overview\nSolves: problem\nTakeaway: insight\nengineering\n```"
        )
        result = parse_llm_response(response)
        assert result.success
        assert result.header == "Title Here"
        assert result.primary_tag == "engineering"

    def test_with_preamble(self) -> None:
        """Preamble lines like 'Here are...' are skipped."""
        response = (
            "Here are the 5 lines:\n"
            "Actual Title\n"
            "Type: overview\n"
            "Solves: problem\n"
            "Takeaway: insight\n"
            "devops"
        )
        result = parse_llm_response(response)
        assert result.success
        assert result.header == "Actual Title"
        assert result.primary_tag == "devops"

    def test_tag_alias_in_response(self) -> None:
        """Non-canonical tag in response is resolved via alias."""
        response = (
            "Cloud Deployment Strategies\n"
            "Type: guide\n"
            "Solves: deployment complexity\n"
            "Takeaway: use containers\n"
            "infrastructure"
        )
        result = parse_llm_response(response)
        assert result.success
        assert result.primary_tag == "devops"

    def test_too_few_lines(self) -> None:
        """Fewer than 3 usable lines marks failure."""
        response = "Just a title"
        result = parse_llm_response(response)
        assert not result.success
        assert "usable lines" in result.error

    def test_empty_response(self) -> None:
        """Empty response marks failure."""
        result = parse_llm_response("")
        assert not result.success

    def test_missing_tag_defaults_to_other(self) -> None:
        """Missing or unrecognizable tag defaults to 'other'."""
        response = (
            "Some Title\n"
            "Type: overview\n"
            "Solves: problem\n"
            "Takeaway: insight\n"
            "Here is a weird last line that is not a tag"
        )
        result = parse_llm_response(response)
        assert result.success
        assert result.primary_tag == "other"


class TestBuildUserPrompt:
    """Tests for user prompt construction.

    Author: Leif Naess
    """

    def test_wraps_in_xml_tags(self) -> None:
        """Content is wrapped in <article-content> XML tags."""
        prompt = build_user_prompt("My Title", "Article body here")
        assert "<article-content>" in prompt
        assert "</article-content>" in prompt
        assert "Title: My Title" in prompt
        assert "Article body here" in prompt

    def test_truncates_long_content(self) -> None:
        """Content beyond 3000 chars is truncated."""
        long_content = "x" * 10000
        prompt = build_user_prompt("Title", long_content)
        # The prompt includes title + tags + content, but content is capped
        assert len(prompt) < 4000

    def test_handles_empty_content(self) -> None:
        """Empty content produces valid prompt."""
        prompt = build_user_prompt("Title", "")
        assert "<article-content>" in prompt
        assert "Title: Title" in prompt


class TestParseLlmResponseExpanded:
    """Tests for the optional ``expanded`` fenced block in LLM output.

    Author: Leif Naess
    """

    def test_response_without_fence_yields_none(self) -> None:
        """A standard 5-line response leaves summary_expanded as None."""
        response = (
            "PostgreSQL pgvector: Semantic Search Without a Vector DB\n"
            "Type: Technical tutorial on embedding storage\n"
            "Solves: Eliminates need for dedicated vector databases\n"
            "Takeaway: pgvector matches Pinecone at small scale\n"
            "ai-ml"
        )
        result = parse_llm_response(response)
        assert result.success
        assert result.summary_expanded is None

    def test_response_with_fence_captures_block_verbatim(self) -> None:
        """A response with ```expanded fence stores the four lines as one string."""
        response = (
            "PostgreSQL pgvector: Semantic Search Without a Vector DB\n"
            "Type: Technical tutorial on embedding storage\n"
            "Solves: Eliminates need for dedicated vector databases\n"
            "Takeaway: pgvector matches Pinecone at small scale\n"
            "ai-ml\n"
            "```expanded\n"
            "Claim: pgvector hits 10ms p99 at 1M rows on a single node.\n"
            "Number: ~10x cheaper than Pinecone at this scale.\n"
            "Caveat: only with HNSW index, not IVFFlat.\n"
            "Reach for: when you already operate Postgres in production.\n"
            "```"
        )
        result = parse_llm_response(response)
        assert result.success
        assert result.summary_expanded is not None
        assert "10ms p99" in result.summary_expanded
        assert "HNSW" in result.summary_expanded
        assert "Reach for" in result.summary_expanded
        # Block content captured verbatim — the fence markers themselves are stripped
        assert "```" not in result.summary_expanded

    def test_malformed_fence_no_close_yields_none(self) -> None:
        """A fence with no closing ``` does not crash and yields None."""
        response = (
            "Title\n"
            "Type: x\n"
            "Solves: y\n"
            "Takeaway: z\n"
            "ai-ml\n"
            "```expanded\n"
            "Claim: missing closing fence here"
        )
        result = parse_llm_response(response)
        # Base 5-line parse still succeeds; expanded simply absent
        assert result.success
        assert result.summary_expanded is None


class TestBuildUserPromptExpanded:
    """Tests for the ``expanded`` flag on build_user_prompt.

    Author: Leif Naess
    """

    def test_expanded_true_emits_yes_tag(self) -> None:
        """build_user_prompt(..., expanded=True) injects <expanded-summary>yes</...>."""
        prompt = build_user_prompt("Title", "Body", expanded=True)
        assert "<expanded-summary>yes</expanded-summary>" in prompt

    def test_expanded_false_emits_no_tag(self) -> None:
        """build_user_prompt(..., expanded=False) injects <expanded-summary>no</...>."""
        prompt = build_user_prompt("Title", "Body", expanded=False)
        assert "<expanded-summary>no</expanded-summary>" in prompt

    def test_default_is_no_expanded(self) -> None:
        """Existing callers that omit ``expanded`` get no-expansion behavior."""
        prompt = build_user_prompt("Title", "Body")
        assert "<expanded-summary>no</expanded-summary>" in prompt


class TestSystemPromptExpandedRules:
    """Tests for the SYSTEM_PROMPT instructions covering the expanded block.

    Author: Leif Naess
    """

    def test_prompt_mentions_conditional_emission(self) -> None:
        """SYSTEM_PROMPT must instruct conditional emission of the expanded block."""
        assert "<expanded-summary>" in SYSTEM_PROMPT
        assert "yes" in SYSTEM_PROMPT
        assert "```expanded" in SYSTEM_PROMPT

    def test_prompt_mentions_four_line_shape(self) -> None:
        """SYSTEM_PROMPT documents the 4-line A/B/C/D structure inside the fence."""
        # The fence body should describe four lines; we check for the shape markers
        # without being brittle about exact wording.
        lower = SYSTEM_PROMPT.lower()
        assert "claim" in lower or "thesis" in lower
        assert "number" in lower or "example" in lower or "artefact" in lower
        assert "caveat" in lower or "limit" in lower or "scope" in lower
        assert "reach for" in lower or "when a reader" in lower


class TestSummarizeArticleExpanded:
    """Tests that summarize_article threads ``expanded`` through to the user prompt.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_threads_expanded_flag_to_router_messages(self) -> None:
        """summarize_article(expanded=True) sends a prompt containing the yes tag."""
        router = MagicMock()
        router.complete = AsyncMock(
            return_value=MagicMock(
                text="T\nType: x\nSolves: y\nTakeaway: z\nai-ml",
            )
        )
        await summarize_article(router, "Title", "Body", expanded=True)
        sent = router.complete.call_args.kwargs["messages"][0]["content"]
        assert "<expanded-summary>yes</expanded-summary>" in sent

    @pytest.mark.anyio
    async def test_default_does_not_request_expansion(self) -> None:
        """summarize_article without ``expanded`` defaults to no-expansion behavior."""
        router = MagicMock()
        router.complete = AsyncMock(
            return_value=MagicMock(
                text="T\nType: x\nSolves: y\nTakeaway: z\nai-ml",
            )
        )
        await summarize_article(router, "Title", "Body")
        sent = router.complete.call_args.kwargs["messages"][0]["content"]
        assert "<expanded-summary>no</expanded-summary>" in sent


class TestSummarizeArticleEmptyBody:
    """An article with no body never reaches the model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_empty_body_fails_without_llm_call(self) -> None:
        """Notion pages with an empty body were sent to GLM and failed as 0 lines."""
        router = MagicMock()
        router.complete = AsyncMock()

        result = await summarize_article(router, "Empty page", "  \n ")

        assert result.success is False
        assert result.error == "empty article body"
        router.complete.assert_not_awaited()


class TestBatchSummarizeExpanded:
    """Tests that batch_summarize routes per-article ``expanded`` flags to the router.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_per_article_expanded_threaded_to_router(self) -> None:
        """Each article's ``expanded`` flag is reflected in its own user prompt."""
        captured: list[str] = []

        async def fake_complete(**kwargs: object) -> MagicMock:
            messages = kwargs["messages"]
            assert isinstance(messages, list)
            captured.append(messages[0]["content"])  # type: ignore[index]
            return MagicMock(text="T\nType: x\nSolves: y\nTakeaway: z\nai-ml")

        router = MagicMock()
        router.complete = AsyncMock(side_effect=fake_complete)

        articles = [
            (1, "Short", "Body 1", False),
            (2, "Long", "Body 2", True),
        ]
        await batch_summarize(router, articles)

        assert len(captured) == 2
        assert "<expanded-summary>no</expanded-summary>" in captured[0]
        assert "<expanded-summary>yes</expanded-summary>" in captured[1]
