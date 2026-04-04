"""Tests for article summarizer service.

Author: Leif Naess
"""

from aios.services.article_summarizer import (
    build_user_prompt,
    parse_llm_response,
    resolve_tag,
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
