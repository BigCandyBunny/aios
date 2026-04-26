"""Tests for article publisher service.

Author: Leif Naess
"""

from aios.models.article import Article, ArticleSource, DownloadStatus, SummarizeStatus
from aios.services.article_publisher import (
    generate_category_abstract,
    generate_category_index,
    generate_overview,
    generate_summary_card,
    slugify,
)


def _make_article(
    id: int = 1,
    title: str = "Test Article",
    header: str = "Test Header",
    abstract1: str = "Type: test",
    abstract2: str = "Solves: testing",
    abstract3: str = "Takeaway: tests work",
    tag: str = "ai-ml",
    url: str = "https://medium.com/p/test",
    url_hash: str = "a" * 64,
) -> Article:
    """Create a test Article instance.

    Author: Leif Naess
    """
    article = Article(
        id=id,
        source=ArticleSource.MEDIUM,
        source_url=url,
        url_hash=url_hash,
        title=title,
        slug=slugify(header),
        header=header,
        abstract_line1=abstract1,
        abstract_line2=abstract2,
        abstract_line3=abstract3,
        primary_tag=tag,
        download_status=DownloadStatus.COMPLETED,
        summarize_status=SummarizeStatus.COMPLETED,
    )
    return article


class TestGenerateSummaryCard:
    """Tests for summary card generation.

    Author: Leif Naess
    """

    def test_format(self) -> None:
        """Summary card has correct format."""
        article = _make_article()
        card = generate_summary_card(article)
        assert card.startswith("# Test Header\n")
        assert "> Type: test\n" in card
        assert "> Solves: testing\n" in card
        assert "> Takeaway: tests work\n" in card
        assert "Source: https://medium.com/p/test\n" in card
        assert "Article ID: 1\n" in card

    def test_size(self) -> None:
        """Summary card is under 1KB."""
        article = _make_article()
        card = generate_summary_card(article)
        assert len(card.encode("utf-8")) < 1024

    def test_falls_back_to_title(self) -> None:
        """Uses title when header is None."""
        article = _make_article(header="")
        article.header = None
        card = generate_summary_card(article)
        assert card.startswith("# Test Article\n")


class TestGenerateCategoryIndex:
    """Tests for per-category INDEX.md generation.

    Author: Leif Naess
    """

    def test_format(self) -> None:
        """INDEX.md has correct format."""
        articles = [
            _make_article(id=1, header="First Article"),
            _make_article(id=2, header="Second Article"),
        ]
        index = generate_category_index("ai-ml", articles)
        assert "# Ai Ml Articles (2)" in index
        assert "- [First Article]" in index
        assert "- [Second Article]" in index

    def test_sorted(self) -> None:
        """Articles are sorted by header."""
        articles = [
            _make_article(id=1, header="Zebra"),
            _make_article(id=2, header="Alpha"),
        ]
        index = generate_category_index("ai-ml", articles)
        alpha_pos = index.index("Alpha")
        zebra_pos = index.index("Zebra")
        assert alpha_pos < zebra_pos

    def test_includes_id_marker(self) -> None:
        """Slice 5: each entry carries a [#N] marker for the get_article_summary chain."""
        articles = [
            _make_article(id=42, header="First Article"),
            _make_article(id=4711, header="Second Article"),
        ]
        index = generate_category_index("ai-ml", articles)
        assert "[#42]" in index
        assert "[#4711]" in index

    def test_id_marker_appears_after_link(self) -> None:
        """The [#N] marker sits between the link and the type abstract for grep-ability."""
        articles = [_make_article(id=99, header="Anchor")]
        index = generate_category_index("ai-ml", articles)
        # Expected line shape: "- [Anchor](anchor.md) [#99] -- Type: test"
        line = next(line for line in index.splitlines() if "Anchor" in line)
        link_end = line.index(".md)")
        marker_pos = line.index("[#99]")
        type_pos = line.index("Type:")
        assert link_end < marker_pos < type_pos


class TestGenerateCategoryAbstract:
    """Tests for category .abstract.md generation.

    Author: Leif Naess
    """

    def test_format(self) -> None:
        """Abstract is a single line with count."""
        abstract = generate_category_abstract("ai-ml", 847)
        assert "Ai Ml" in abstract
        assert "847" in abstract
        assert abstract.endswith("\n")
        assert abstract.count("\n") == 1


class TestGenerateOverview:
    """Tests for top-level .overview.md generation.

    Author: Leif Naess
    """

    def test_format(self) -> None:
        """Overview has table with counts."""
        tag_counts = {"ai-ml": 500, "engineering": 200}
        overview = generate_overview(tag_counts)
        assert "700 articles" in overview
        assert "| Ai Ml | 500 |" in overview
        assert "| Engineering | 200 |" in overview


class TestSlugify:
    """Tests for publisher slugify.

    Author: Leif Naess
    """

    def test_basic(self) -> None:
        """Basic slugification."""
        assert slugify("Hello World") == "hello-world"

    def test_max_length(self) -> None:
        """Slug capped at 80 chars."""
        assert len(slugify("a" * 200)) <= 80
