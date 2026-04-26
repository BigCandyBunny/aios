"""Tests for Medium reading list scraper and binary state persistence.

Author: Leif Naess
"""

import pickle
from pathlib import Path

from aios.services.article_scraper import (
    extract_reading_list_urls,
    load_known_urls,
    normalize_url,
    save_known_urls,
)


class TestLoadKnownUrls:
    """Tests for loading URL sets from binary state files.

    Author: Leif Naess
    """

    def test_missing_file_returns_empty(self, tmp_path: Path) -> None:
        """Returns empty frozenset when file does not exist."""
        result = load_known_urls(tmp_path / "nonexistent.bin")
        assert result == frozenset()

    def test_loads_existing_frozenset(self, tmp_path: Path) -> None:
        """Correctly deserializes a pickled frozenset."""
        urls = frozenset({"https://medium.com/@user/article-abc12345"})
        state_file = tmp_path / "state.bin"
        state_file.write_bytes(pickle.dumps(urls))

        result = load_known_urls(state_file)
        assert result == urls

    def test_loads_set_as_frozenset(self, tmp_path: Path) -> None:
        """Converts a pickled set to frozenset."""
        urls = {"https://medium.com/@user/article-abc12345"}
        state_file = tmp_path / "state.bin"
        state_file.write_bytes(pickle.dumps(urls))

        result = load_known_urls(state_file)
        assert isinstance(result, frozenset)
        assert result == frozenset(urls)

    def test_corrupt_file_returns_empty(self, tmp_path: Path) -> None:
        """Returns empty frozenset on corrupt data."""
        state_file = tmp_path / "state.bin"
        state_file.write_bytes(b"not a valid pickle")

        result = load_known_urls(state_file)
        assert result == frozenset()

    def test_wrong_type_returns_empty(self, tmp_path: Path) -> None:
        """Returns empty frozenset when file contains wrong type."""
        state_file = tmp_path / "state.bin"
        state_file.write_bytes(pickle.dumps("not a set"))

        result = load_known_urls(state_file)
        assert result == frozenset()


class TestSaveKnownUrls:
    """Tests for writing URL sets to binary state files.

    Author: Leif Naess
    """

    def test_creates_parent_dirs(self, tmp_path: Path) -> None:
        """Creates intermediate directories if needed."""
        state_file = tmp_path / "sub" / "dir" / "state.bin"
        urls = frozenset({"https://medium.com/@user/article-abc12345"})

        save_known_urls(state_file, urls)
        assert state_file.exists()

    def test_round_trip(self, tmp_path: Path) -> None:
        """Save then load returns identical set."""
        state_file = tmp_path / "state.bin"
        urls = frozenset(
            {
                "https://medium.com/@alice/first-abc12345",
                "https://medium.com/@bob/second-def67890",
            }
        )

        save_known_urls(state_file, urls)
        result = load_known_urls(state_file)
        assert result == urls

    def test_atomic_write_no_tmp_left(self, tmp_path: Path) -> None:
        """Temporary file is cleaned up after write."""
        state_file = tmp_path / "state.bin"
        save_known_urls(state_file, frozenset())

        tmp_file = state_file.with_suffix(".tmp")
        assert not tmp_file.exists()
        assert state_file.exists()

    def test_overwrites_existing(self, tmp_path: Path) -> None:
        """Overwrites previous state completely."""
        state_file = tmp_path / "state.bin"
        old = frozenset({"https://medium.com/@user/old-abc12345"})
        new = frozenset({"https://medium.com/@user/new-def67890"})

        save_known_urls(state_file, old)
        save_known_urls(state_file, new)

        result = load_known_urls(state_file)
        assert result == new


class TestDeltaComputation:
    """Tests for set-difference delta detection.

    Author: Leif Naess
    """

    def test_new_urls_detected(self) -> None:
        """Delta correctly identifies new URLs."""
        previous = frozenset(
            {
                "https://medium.com/@user/old-abc12345",
            }
        )
        current = frozenset(
            {
                "https://medium.com/@user/old-abc12345",
                "https://medium.com/@user/new-def67890",
            }
        )

        new_urls = current - previous
        assert new_urls == {"https://medium.com/@user/new-def67890"}

    def test_empty_when_identical(self) -> None:
        """Returns empty set when lists are identical."""
        urls = frozenset(
            {
                "https://medium.com/@user/article-abc12345",
            }
        )
        assert urls - urls == frozenset()

    def test_first_run_all_new(self) -> None:
        """First run (empty previous) treats everything as new."""
        previous: frozenset[str] = frozenset()
        current = frozenset(
            {
                "https://medium.com/@user/a-abc12345",
                "https://medium.com/@user/b-def67890",
            }
        )

        assert current - previous == current

    def test_removed_urls_ignored(self) -> None:
        """URLs removed from reading list don't appear in delta."""
        previous = frozenset(
            {
                "https://medium.com/@user/kept-abc12345",
                "https://medium.com/@user/removed-def67890",
            }
        )
        current = frozenset(
            {
                "https://medium.com/@user/kept-abc12345",
            }
        )

        new_urls = current - previous
        assert new_urls == set()


class TestExtractReadingListUrls:
    """Tests for URL extraction from reading list HTML.

    Author: Leif Naess
    """

    def test_extracts_medium_article_urls(self) -> None:
        """Extracts URLs matching Medium article patterns."""
        html = """
        <html><body>
        <a href="https://medium.com/@alice/my-great-article-ca44430f4df6">Article 1</a>
        <a href="https://medium.com/p/another-article-b8ea21bc9a00">Article 2</a>
        </body></html>
        """
        urls = extract_reading_list_urls(html)
        assert len(urls) == 2

    def test_extracts_subdomain_publication_urls(self) -> None:
        """Extracts URLs from Medium subdomain publications."""
        html = """
        <html><body>
        <a href="https://towardsdatascience.com/some-article-abcdef1234567890">TDS</a>
        <a href="https://betterprogramming.pub/another-one-12345678aabbccdd">BP</a>
        <a href="https://levelup.com/level-up-abcd12345678">LU</a>
        </body></html>
        """
        urls = extract_reading_list_urls(html)
        assert len(urls) == 3

    def test_filters_non_article_urls(self) -> None:
        """Ignores navigation, profile, and tag links."""
        html = """
        <html><body>
        <a href="https://medium.com/@alice">Profile</a>
        <a href="https://medium.com/tag/python">Tag</a>
        <a href="https://medium.com/">Home</a>
        <a href="https://twitter.com/user/status/12345678">Twitter</a>
        </body></html>
        """
        urls = extract_reading_list_urls(html)
        assert len(urls) == 0

    def test_normalizes_extracted_urls(self) -> None:
        """Extracted URLs are normalized (no query params)."""
        html = """
        <html><body>
        <a href="https://medium.com/@user/great-post-ca44430f4df6?source=reading_list">Link</a>
        </body></html>
        """
        urls = extract_reading_list_urls(html)
        assert len(urls) == 1
        url = urls.pop()
        assert "?" not in url

    def test_deduplicates_same_url(self) -> None:
        """Same URL appearing twice is deduplicated."""
        html = """
        <html><body>
        <a href="https://medium.com/@user/great-post-ca44430f4df6">Link 1</a>
        <a href="https://medium.com/@user/great-post-ca44430f4df6?src=rss">Link 2</a>
        </body></html>
        """
        urls = extract_reading_list_urls(html)
        assert len(urls) == 1

    def test_empty_html(self) -> None:
        """Returns empty set for empty HTML."""
        assert extract_reading_list_urls("") == set()
        assert extract_reading_list_urls("<html></html>") == set()


class TestFullDeltaFlow:
    """End-to-end test for state file + delta detection flow.

    Author: Leif Naess
    """

    def test_full_flow(self, tmp_path: Path) -> None:
        """Simulate two runs: first populates state, second finds delta."""
        state_file = tmp_path / "state.bin"

        # Run 1: bootstrap with 3 URLs
        run1_urls = frozenset(
            {
                normalize_url("https://medium.com/@alice/article-1-abc12345"),
                normalize_url("https://medium.com/@bob/article-2-def67890"),
                normalize_url("https://medium.com/@charlie/article-3-11223344"),
            }
        )
        save_known_urls(state_file, run1_urls)

        # Run 2: reading list now has 4 URLs (1 new)
        run2_urls = run1_urls | {
            normalize_url("https://medium.com/@dave/article-4-aabbccdd"),
        }

        previous = load_known_urls(state_file)
        new_urls = frozenset(run2_urls) - previous

        assert len(new_urls) == 1
        assert normalize_url("https://medium.com/@dave/article-4-aabbccdd") in new_urls

        # Save updated state
        save_known_urls(state_file, frozenset(run2_urls))
        assert load_known_urls(state_file) == frozenset(run2_urls)
