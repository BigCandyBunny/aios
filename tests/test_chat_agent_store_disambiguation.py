"""The knowledge hub and the context hub must not be confusable in the prompt.

Regression cover for 2026-08-13. ``read_context`` described itself as "the
context hub knowledge store", which is the most literal match for the user's
phrase "search my personal knowledge hub" — so GLM 5.2 answered knowledge-hub
questions out of the markdown notes vault and never touched the article corpus.
The KH routing canary caught it; Claude had been resolving the same ambiguity by
convention, which is not a guarantee.

These are text assertions, deliberately. Which tool a model picks is only
provable end-to-end (scripts/kh_routing_canary.sh reads the Postgres index
counters after a real call). What is worth pinning here is that the prompt still
draws the distinction at all, so it cannot be quietly edited back out.

Author: Leif Naess
"""

from aios.agents.chat_agent import ARTICLE_TOOL_INSTRUCTION, create_chat_agent


class TestStoreDisambiguation:
    """The two stores are named, separated, and bound to distinct tools.

    Author: Leif Naess
    """

    def test_knowledge_hub_is_bound_to_search_articles(self) -> None:
        """The user's phrase for the corpus routes to the corpus tool."""
        text = ARTICLE_TOOL_INSTRUCTION.lower()
        assert "knowledge hub" in text
        assert "search_articles" in text
        knowledge_hub_at = text.index("knowledge hub is the")
        assert "search_articles" in text[knowledge_hub_at : knowledge_hub_at + 300]

    def test_context_hub_is_named_as_the_other_store(self) -> None:
        """read_context is explicitly excluded from knowledge-hub requests."""
        text = ARTICLE_TOOL_INSTRUCTION.lower()
        assert "context hub" in text
        assert "read_context" in text
        assert "not a substitute" in text

    def test_corpus_search_precedes_the_web_search(self) -> None:
        """The corpus is the first stage and frames the live web search."""
        text = ARTICLE_TOOL_INSTRUCTION.lower()
        assert "search_web" in text
        assert "first stage" in text
        # The ordering, not the absence of web search — web calls are the design.
        assert "corpus first, then the web" in text

    def test_read_context_docstring_disclaims_the_knowledge_hub(self) -> None:
        """The tool description the model actually reads points elsewhere."""
        agent = create_chat_agent()
        doc = agent._function_toolset.tools["read_context"].description or ""
        assert "not the knowledge hub" in doc.lower()
        assert "search_articles" in doc

    def test_search_articles_docstring_claims_the_knowledge_hub(self) -> None:
        """The corpus tool answers to the name the user uses for it."""
        agent = create_chat_agent()
        doc = agent._function_toolset.tools["search_articles"].description or ""
        assert "knowledge hub" in doc.lower()
