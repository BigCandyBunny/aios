"""Tests for article scraper service.

Author: Leif Naess
"""

import pytest

from aios.services.article_scraper import (
    check_paywalled,
    extract_urls_from_bookmarks,
    is_medium_domain,
    normalize_url,
    slugify,
)


class TestNormalizeUrl:
    """Tests for URL normalization.

    Author: Leif Naess
    """

    def test_strips_query_params(self) -> None:
        """Query parameters are removed."""
        url = "https://medium.com/p/article-abc123?source=reading_list&sk=xyz"
        assert normalize_url(url) == "https://medium.com/p/article-abc123"

    def test_strips_fragment(self) -> None:
        """URL fragments are removed."""
        url = "https://medium.com/p/article-abc123#section-2"
        assert normalize_url(url) == "https://medium.com/p/article-abc123"

    def test_lowercases_hostname(self) -> None:
        """Hostname is lowercased."""
        url = "https://Medium.COM/p/article-abc123"
        assert normalize_url(url) == "https://medium.com/p/article-abc123"

    def test_preserves_path_case(self) -> None:
        """Path case is preserved (Medium paths are case-sensitive)."""
        url = "https://medium.com/p/My-Article-Title-abc123"
        assert normalize_url(url) == "https://medium.com/p/My-Article-Title-abc123"

    def test_strips_trailing_slash(self) -> None:
        """Trailing slash is removed from path."""
        url = "https://medium.com/p/article-abc123/"
        assert normalize_url(url) == "https://medium.com/p/article-abc123"

    def test_deterministic(self) -> None:
        """Same URL normalizes to the same result."""
        url = "https://medium.com/p/test?source=rss#top"
        assert normalize_url(url) == normalize_url(url)

    def test_different_query_params_same_result(self) -> None:
        """URLs differing only in query params normalize identically."""
        url1 = "https://medium.com/p/article-abc?source=a"
        url2 = "https://medium.com/p/article-abc?source=b&utm=x"
        assert normalize_url(url1) == normalize_url(url2)


class TestIsMediumDomain:
    """Tests for Medium domain detection.

    Author: Leif Naess
    """

    def test_medium_com(self) -> None:
        """medium.com is a Medium domain."""
        assert is_medium_domain("https://medium.com/p/article")

    def test_subdomain(self) -> None:
        """author.medium.com is a Medium domain."""
        assert is_medium_domain("https://johndoe.medium.com/my-article")

    def test_towardsdatascience(self) -> None:
        """towardsdatascience.com is NOT a Medium domain."""
        assert not is_medium_domain("https://towardsdatascience.com/article")

    def test_betterprogramming(self) -> None:
        """betterprogramming.pub is NOT a Medium domain."""
        assert not is_medium_domain("https://betterprogramming.pub/article")


class TestSlugify:
    """Tests for slug generation.

    Author: Leif Naess
    """

    def test_basic(self) -> None:
        """Simple title becomes kebab-case."""
        assert slugify("Hello World") == "hello-world"

    def test_special_chars(self) -> None:
        """Special characters are stripped."""
        assert slugify("What's New in AI?") == "whats-new-in-ai"

    def test_max_length(self) -> None:
        """Slug is capped at 80 characters."""
        long_title = "a" * 200
        assert len(slugify(long_title)) <= 80

    def test_empty_string(self) -> None:
        """Empty string returns empty slug."""
        assert slugify("") == ""

    def test_unicode(self) -> None:
        """Unicode characters are handled."""
        result = slugify("Schrödinger's Computer")
        assert result == "schrödingers-computer"


class TestCheckPaywalled:
    """Tests for paywall detection.

    Author: Leif Naess
    """

    def test_paywalled_content(self) -> None:
        """Paywall markers are detected."""
        content = "Some text\nCreate an account to read the full story\nMore text"
        assert check_paywalled(content)

    def test_member_only(self) -> None:
        """Member-only marker is detected."""
        content = "The author made this story available to Medium members only"
        assert check_paywalled(content)

    def test_clean_content(self) -> None:
        """Content without markers is not flagged."""
        content = "# A Great Article\n\nFull content here..."
        assert not check_paywalled(content)


class TestExtractUrlsFromBookmarks:
    """Tests for bookmark URL extraction.

    Author: Leif Naess
    """

    def test_extracts_urls(self, tmp_path: pytest.TempPathFactory) -> None:
        """URLs are extracted from bookmark HTML."""
        html = """
        <html><body>
        <a href="https://medium.com/p/article-1">Article 1</a>
        <a href="https://towardsdatascience.com/article-2">Article 2</a>
        <a href="not-a-url">Invalid</a>
        </body></html>
        """
        bookmark_file = tmp_path / "test.html"  # type: ignore[operator]
        bookmark_file.write_text(html)

        urls = extract_urls_from_bookmarks(bookmark_file)  # type: ignore[arg-type]
        assert len(urls) == 2
        assert "https://medium.com/p/article-1" in urls
        assert "https://towardsdatascience.com/article-2" in urls
        assert "not-a-url" not in urls

    def test_empty_file(self, tmp_path: pytest.TempPathFactory) -> None:
        """Empty HTML returns no URLs."""
        bookmark_file = tmp_path / "empty.html"  # type: ignore[operator]
        bookmark_file.write_text("<html></html>")

        urls = extract_urls_from_bookmarks(bookmark_file)  # type: ignore[arg-type]
        assert urls == []
