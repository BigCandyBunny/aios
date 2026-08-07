"""Tests for article publisher service.

Author: Leif Naess
"""

import re
from pathlib import Path

import pytest

from aios.models.article import Article, ArticleSource, DownloadStatus, SummarizeStatus
from aios.services.article_publisher import (
    MAX_INDEX_ENTRIES,
    ArticlePublisher,
    _split_alphabetical,
    generate_category_abstract,
    generate_category_index,
    generate_overview,
    generate_summary_card,
    resolve_area_slugs,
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


class TestPublishArticlesIndexScope:
    """The area index must cover the whole area, not just the published batch.

    Regression cover for the truncation bug: ``publish_articles`` grouped the
    incoming batch by area and rewrote each touched area's INDEX.md from that
    batch alone, deleting the ``INDEX-*.md`` shards on the way. Every
    incremental publish therefore replaced a full index with a few entries --
    ai-ml went from 306 listed articles to 168 in a single run while 2140
    summary cards sat intact on disk.

    Author: Leif Naess
    """

    @pytest.fixture
    def publisher(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ArticlePublisher:
        """An ArticlePublisher pointed at a temp clone, with git stubbed out."""
        pub = ArticlePublisher(repo_url="git@example.com:test/hub.git", clone_path=str(tmp_path))
        monkeypatch.setattr(pub, "_ensure_repo", lambda: None)
        (tmp_path / "2-areas" / "ai-ml").mkdir(parents=True)
        return pub

    def test_index_covers_area_not_just_batch(
        self, publisher: ArticlePublisher, tmp_path: Path
    ) -> None:
        """Publishing one article rewrites the index from the full area set."""
        batch = [_make_article(id=3, header="Gamma", url_hash="c" * 64)]
        whole_area = [
            _make_article(id=1, header="Alpha", url_hash="a" * 64),
            _make_article(id=2, header="Beta", url_hash="b" * 64),
            batch[0],
        ]

        publisher.publish_articles(batch, index_articles={"ai-ml": whole_area})

        index = (tmp_path / "2-areas" / "ai-ml" / "INDEX.md").read_text()
        assert "(3)" in index.splitlines()[0]
        for header in ("Alpha", "Beta", "Gamma"):
            assert header in index

    def test_only_batch_articles_get_cards(
        self, publisher: ArticlePublisher, tmp_path: Path
    ) -> None:
        """Index breadth must not cause unrelated cards to be rewritten."""
        batch = [_make_article(id=3, header="Gamma", url_hash="c" * 64)]
        whole_area = [
            _make_article(id=1, header="Alpha", url_hash="a" * 64),
            batch[0],
        ]

        results = publisher.publish_articles(batch, index_articles={"ai-ml": whole_area})

        assert [article_id for article_id, _ in results] == [3]
        area_dir = tmp_path / "2-areas" / "ai-ml"
        assert (area_dir / "gamma.md").exists()
        assert not (area_dir / "alpha.md").exists()

    def test_large_area_shards_rebuilt_from_full_set(
        self, publisher: ArticlePublisher, tmp_path: Path
    ) -> None:
        """A stale shard is replaced, and the shards hold every area article."""
        area_dir = tmp_path / "2-areas" / "ai-ml"
        (area_dir / "INDEX-stale.md").write_text("stale shard\n", encoding="utf-8")

        count = MAX_INDEX_ENTRIES + 1
        whole_area = [
            _make_article(id=i, header=f"Article {i:04d}", url_hash=f"{i:064d}")
            for i in range(count)
        ]
        batch = [whole_area[0]]

        publisher.publish_articles(batch, index_articles={"ai-ml": whole_area})

        assert not (area_dir / "INDEX-stale.md").exists()
        shards = sorted(area_dir.glob("INDEX-*.md"))
        assert shards, "expected shard files for an area over MAX_INDEX_ENTRIES"
        listed = sum(
            len([ln for ln in s.read_text().splitlines() if ln.startswith("- ")]) for s in shards
        )
        assert listed == count


class TestChunkLabelsAreAscii:
    """Shard labels become filenames, so they must stay ASCII.

    ``str.isalpha()`` is true for CJK, Cyrillic and other non-Latin letters, so
    a header starting with one used to become a shard label and produce a file
    like ``INDEX-w-期.md``.

    Author: Leif Naess
    """

    def _labels(self, headers: list[str]) -> list[str]:
        """Split one article per header and return the resulting shard labels."""
        articles = [
            _make_article(id=i, header=h, url_hash=f"{i:064d}") for i, h in enumerate(headers)
        ]
        return [label for label, _ in _split_alphabetical(articles)]

    def test_non_latin_header_does_not_leak_into_label(self) -> None:
        """A CJK-initial header buckets under '#' instead of naming the shard."""
        labels = self._labels(["Widgets", "期待される結果"])

        for label in labels:
            assert label.isascii(), f"non-ASCII shard label: {label!r}"

    def test_every_label_is_filename_safe(self) -> None:
        """Cyrillic, accented and symbol-initial headers all yield ASCII labels."""
        labels = self._labels(["Апрель", "Ölandsbron", "42 Things", "Normal", "期"])

        for label in labels:
            assert label.isascii(), f"non-ASCII shard label: {label!r}"
            assert "/" not in label

    def test_accented_latin_groups_under_base_letter(self) -> None:
        """'Ölandsbron' belongs with O, not with the symbol bucket."""
        articles = [
            _make_article(id=1, header="Ölandsbron", url_hash="1" * 64),
            _make_article(id=2, header="Oslo", url_hash="2" * 64),
        ]

        chunks = _split_alphabetical(articles)

        assert len(chunks) == 1
        assert chunks[0][0] == "O"

    def test_digit_initial_still_buckets_to_hash(self) -> None:
        """Existing '#' behaviour for non-letters is unchanged."""
        articles = [_make_article(id=1, header="42 Things", url_hash="1" * 64)]

        assert _split_alphabetical(articles)[0][0] == "#"


class TestSlugConsistency:
    """Index links must name the file the card writer actually creates.

    The card writer de-duplicates colliding slugs by appending ``url_hash[:8]``
    while the index recomputed the link as plain ``slugify(header)``, so every
    collision produced a dead link -- 4 of them in the live hub. Worse, the
    suffix landed on whichever article happened to be written first, so the
    assignment changed between runs and ``hub_file_path`` drifted from disk.

    Author: Leif Naess
    """

    def _colliding_pair(self) -> list[Article]:
        """Two articles in one area whose headers slugify identically."""
        return [
            _make_article(id=42, header="Same Header", url_hash="a" * 64),
            _make_article(id=7, header="Same Header", url_hash="b" * 64),
        ]

    def test_index_links_resolve_to_written_cards(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every link in a generated index points at a file that exists."""
        pub = ArticlePublisher(repo_url="git@example.com:t/h.git", clone_path=str(tmp_path))
        monkeypatch.setattr(pub, "_ensure_repo", lambda: None)
        (tmp_path / "2-areas" / "ai-ml").mkdir(parents=True)
        articles = self._colliding_pair()

        pub.publish_articles(articles, index_articles={"ai-ml": articles})

        area_dir = tmp_path / "2-areas" / "ai-ml"
        links = re.findall(r"^- \[[^]]*\]\(([^)]+)\)", (area_dir / "INDEX.md").read_text(), re.M)
        cards = {p.name for p in area_dir.glob("*.md") if not p.name.startswith("INDEX")}

        assert len(links) == 2
        # Distinct links, and the set of links is exactly the set of cards --
        # two entries pointing at one file is the bug, not a pass.
        assert len(set(links)) == 2
        assert set(links) == cards

    def test_slug_assignment_is_deterministic(self) -> None:
        """Input order must not change which article keeps the bare slug."""
        forward = resolve_area_slugs(self._colliding_pair())
        reversed_order = resolve_area_slugs(list(reversed(self._colliding_pair())))

        assert len(forward) == 2
        assert forward == reversed_order

    def test_colliding_articles_get_distinct_slugs(self) -> None:
        """A collision still yields two different filenames."""
        slugs = resolve_area_slugs(self._colliding_pair())

        assert len(set(slugs.values())) == 2
