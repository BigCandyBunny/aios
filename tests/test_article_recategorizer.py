"""Tests for the article re-categorizer.

Author: Leif Naess
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from aios.models.article import Article
from aios.services.article_recategorizer import _parse_area, batch_recategorize


class TestParseArea:
    """An unparseable response is a failure, not 'innovation'.

    Regression: GLM returned empty content and every such article was filed
    under 'innovation' while the batch counted it as a success.

    Author: Leif Naess
    """

    def test_exact_and_fuzzy(self) -> None:
        """Valid names pass through, decorated ones are cleaned."""
        assert _parse_area("llms") == "llms"
        assert _parse_area("- Area: Claude-Code\n") == "claude-code"
        assert _parse_area("The best fit is machine-learning.") == "machine-learning"

    def test_empty_response_is_none(self) -> None:
        """Empty or whitespace content is not an area."""
        assert _parse_area("") is None
        assert _parse_area("   \n") is None

    def test_unmatched_response_is_none(self) -> None:
        """A refusal or free text that names no area is not an area."""
        assert _parse_area("I cannot answer that") is None


class TestBatchRecategorize:
    """Batch accounting for unparseable responses.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_unparseable_counts_as_failure_and_skips_callback(self) -> None:
        """An empty model response is a failure; on_result is not invoked."""
        router = MagicMock()
        router.complete = AsyncMock(return_value=MagicMock(text=""))
        article = MagicMock(spec=Article)
        article.id = 7
        article.header = "H"
        article.title = "T"
        article.abstract_line1 = article.abstract_line2 = article.abstract_line3 = ""
        on_result = AsyncMock()

        successes, failures = await batch_recategorize(router, [article], on_result=on_result)

        assert (successes, failures) == (0, 1)
        on_result.assert_not_awaited()
