"""Web search tool for agents.

Author: Leif Naess
"""

import logging

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

SEARCH_TIMEOUT = 15.0


class WebSearchInput(BaseModel):
    """Input schema for web search tool.

    Author: Leif Naess
    """

    query: str = Field(description="The search query")
    max_results: int = Field(default=5, ge=1, le=10, description="Number of results to return")


class WebSearchResult(BaseModel):
    """A single search result.

    Author: Leif Naess
    """

    title: str
    url: str
    snippet: str


async def web_search(query: str, max_results: int = 5) -> list[WebSearchResult]:
    """Search the web using a search API.

    Returns a list of search results with title, URL, and snippet.
    Uses DuckDuckGo HTML as a fallback search provider.

    Author: Leif Naess
    """
    logger.info("Web search: query=%r max_results=%d", query, max_results)

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                headers={"User-Agent": "AIOS/0.1"},
                timeout=SEARCH_TIMEOUT,
                follow_redirects=True,
            )
            response.raise_for_status()
            return _parse_ddg_html(response.text, max_results)
    except httpx.HTTPError:
        logger.exception("Web search failed for query=%r", query)
        return []


def _parse_ddg_html(html: str, max_results: int) -> list[WebSearchResult]:
    """Parse DuckDuckGo HTML search results.

    Author: Leif Naess
    """
    import re

    results: list[WebSearchResult] = []

    # Extract result blocks — DuckDuckGo uses class="result__a" for links
    link_pattern = re.compile(r'class="result__a"[^>]*href="([^"]*)"[^>]*>(.*?)</a>', re.DOTALL)
    snippet_pattern = re.compile(
        r'class="result__snippet"[^>]*>(.*?)</(?:a|span|td|div)', re.DOTALL
    )

    links = link_pattern.findall(html)
    snippets = snippet_pattern.findall(html)

    for i, (url, title) in enumerate(links[:max_results]):
        clean_title = re.sub(r"<[^>]+>", "", title).strip()
        clean_snippet = ""
        if i < len(snippets):
            clean_snippet = re.sub(r"<[^>]+>", "", snippets[i]).strip()

        if url and clean_title:
            results.append(
                WebSearchResult(
                    title=clean_title,
                    url=url,
                    snippet=clean_snippet,
                )
            )

    return results
