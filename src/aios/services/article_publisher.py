"""Article publisher — generate summary cards and push to context hub.

Writes slim summary card .md files (~500 bytes each) and per-category
INDEX.md files to a separate ETL clone of the aios-context repo.
Full article content stays in PostgreSQL.

Author: Leif Naess
"""

import logging
import re
import unicodedata
from pathlib import Path

import git

from aios.models.article import Article

logger = logging.getLogger(__name__)

VALID_TAGS = frozenset(
    {
        "ai-ml",
        "engineering",
        "business-strategy",
        "devops",
        "security",
        "data-science",
        "product",
        "career",
        "open-source",
        "other",
    }
)


def slugify(text: str) -> str:
    """Convert text to a filesystem-safe kebab-case slug.

    Author: Leif Naess

    Args:
        text: The text to slugify.

    Returns:
        A kebab-case slug, max 80 chars.
    """
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text[:80].strip("-")


def generate_summary_card(article: Article) -> str:
    """Generate a Bytedance-format summary card for an article.

    Author: Leif Naess

    Args:
        article: Article with completed summarization.

    Returns:
        Markdown string (~500 bytes) with header, abstract, and source link.
    """
    header = article.header or article.title
    line1 = article.abstract_line1 or ""
    line2 = article.abstract_line2 or ""
    line3 = article.abstract_line3 or ""

    return (
        f"# {header}\n\n"
        f"> {line1}\n"
        f"> {line2}\n"
        f"> {line3}\n\n"
        f"Source: {article.source_url}\n"
        f"Article ID: {article.id}\n"
    )


MAX_INDEX_ENTRIES = 250


def _article_sort_key(article: Article) -> str:
    """Sort key for article listing.

    Author: Leif Naess
    """
    return (article.header or article.title).lower()


def _format_index_entry(article: Article, slug: str) -> str:
    """Format a single INDEX.md entry line.

    The ``[#N]`` marker between the link and the abstract carries the
    article's database ID so the chat / task agent can chain a
    ``read_context`` scan into a typed ``get_article_summary(id)`` call.

    Author: Leif Naess

    Args:
        article: The article to link.
        slug: Its card filename slug, from :func:`resolve_area_slugs`. Never
            recompute this here -- the writer's collision handling would not
            be reflected and the link would dangle.
    """
    header = article.header or article.title
    type_line = article.abstract_line1 or ""
    return f"- [{header}]({slug}.md) [#{article.id}] -- {type_line}"


def generate_category_index(
    tag: str, articles: list[Article], slugs: dict[int, str] | None = None
) -> str:
    """Generate a per-category INDEX.md file.

    For areas under MAX_INDEX_ENTRIES, returns a single index.
    For larger areas, returns a master index that links to sub-indexes.

    Author: Leif Naess

    Args:
        tag: Category tag name.
        articles: Articles in this category.

    Returns:
        Markdown string for the master INDEX.md.
    """
    title = tag.replace("-", " ").title()
    sorted_articles = sorted(articles, key=_article_sort_key)
    if slugs is None:
        slugs = resolve_area_slugs(articles)

    if len(sorted_articles) <= MAX_INDEX_ENTRIES:
        lines = [f"# {title} Articles ({len(sorted_articles)})\n"]
        for article in sorted_articles:
            lines.append(_format_index_entry(article, slugs[article.id]))
        return "\n".join(lines) + "\n"

    # Split into alphabetical sub-indexes
    chunks = _split_alphabetical(sorted_articles)
    lines = [f"# {title} Articles ({len(sorted_articles)})\n"]
    for label, chunk in chunks:
        lines.append(f"- [{label}](INDEX-{label.lower()}.md) ({len(chunk)} articles)")
    return "\n".join(lines) + "\n"


def resolve_area_slugs(articles: list[Article]) -> dict[int, str]:
    """Assign every article in an area its card filename slug.

    This is the single source of truth for a card's filename: the card writer
    and the index generator both consume it, so a link can never name a file
    that was written under a different slug. Assignment is ordered by article
    id rather than input order, so the same area always yields the same
    filenames -- previously the bare slug went to whichever article happened to
    be written first and the suffix moved between runs.

    Author: Leif Naess

    Args:
        articles: Every article in one area.

    Returns:
        Article id -> slug (no ``.md`` suffix), unique within the area.
    """
    slugs: dict[int, str] = {}
    taken: set[str] = set()

    for article in sorted(articles, key=lambda a: a.id):
        base = slugify(article.header or article.title) or f"article-{article.id}"
        slug = base
        if slug in taken:
            slug = f"{base}-{article.url_hash[:8]}"
        if slug in taken:  # same header and same hash prefix
            slug = f"{base}-{article.url_hash[:8]}-{article.id}"
        taken.add(slug)
        slugs[article.id] = slug

    return slugs


def _ascii_bucket(char: str) -> str:
    """Map a header's first character to an ASCII A-Z bucket, or '#'.

    Bucket names become shard filenames (``INDEX-<label>.md``), so they must
    be ASCII. ``str.isalpha()`` is not a sufficient guard: it is true for CJK,
    Cyrillic and every other Unicode letter. Accented Latin is folded to its
    base letter so "Ölandsbron" files under O; anything with no ASCII base
    falls into the "#" bucket alongside digits and symbols.

    Author: Leif Naess

    Args:
        char: First character of the article's header (may be empty).

    Returns:
        A single character in A-Z, or "#".
    """
    for candidate in unicodedata.normalize("NFKD", char.upper()):
        if "A" <= candidate <= "Z":
            return candidate
    return "#"


def _split_alphabetical(
    articles: list[Article],
) -> list[tuple[str, list[Article]]]:
    """Split sorted articles into alphabetical chunks under MAX_INDEX_ENTRIES.

    Groups by first letter, then merges adjacent small groups to avoid
    too many tiny files.

    Author: Leif Naess

    Args:
        articles: Pre-sorted list of articles.

    Returns:
        List of (label, articles) tuples. Label is like "A-F" or "G-M".
    """
    # Group by first letter
    by_letter: dict[str, list[Article]] = {}
    for article in articles:
        first = _ascii_bucket((article.header or article.title)[0:1])
        by_letter.setdefault(first, []).append(article)

    # Merge adjacent letters into chunks under the limit
    chunks: list[tuple[str, list[Article]]] = []
    current_letters: list[str] = []
    current_articles: list[Article] = []

    for letter in sorted(by_letter.keys()):
        if current_articles and len(current_articles) + len(by_letter[letter]) > MAX_INDEX_ENTRIES:
            label = _chunk_label(current_letters)
            chunks.append((label, current_articles))
            current_letters = []
            current_articles = []

        current_letters.append(letter)
        current_articles.extend(by_letter[letter])

    if current_articles:
        label = _chunk_label(current_letters)
        chunks.append((label, current_articles))

    return chunks


def _chunk_label(letters: list[str]) -> str:
    """Create a label like 'A-F' from a list of letters.

    Author: Leif Naess
    """
    if not letters:
        return "misc"
    if len(letters) == 1:
        return letters[0]
    return f"{letters[0]}-{letters[-1]}"


def generate_sub_index(
    tag: str, label: str, articles: list[Article], slugs: dict[int, str] | None = None
) -> str:
    """Generate a sub-index file for a chunk of articles.

    Author: Leif Naess

    Args:
        tag: Category tag name.
        label: Chunk label (e.g., "A-F").
        articles: Articles in this chunk.
        slugs: Slug map for the *whole area* from :func:`resolve_area_slugs`.
            Pass it explicitly -- resolving from the chunk alone would miss
            collisions with articles in the area's other chunks.

    Returns:
        Markdown string for the sub-index.
    """
    title = tag.replace("-", " ").title()
    if slugs is None:
        slugs = resolve_area_slugs(articles)
    lines = [f"# {title} Articles ({label}) — {len(articles)} articles\n"]
    for article in sorted(articles, key=_article_sort_key):
        lines.append(_format_index_entry(article, slugs[article.id]))
    return "\n".join(lines) + "\n"


def generate_category_abstract(tag: str, count: int) -> str:
    """Generate a .abstract.md for a category folder.

    Author: Leif Naess

    Args:
        tag: Category tag name.
        count: Number of articles in this category.

    Returns:
        Single-line abstract string.
    """
    title = tag.replace("-", " ").title()
    return f"{title} -- {count} bookmarked articles\n"


def generate_overview(tag_counts: dict[str, int]) -> str:
    """Generate the top-level .overview.md for the medium section.

    Author: Leif Naess

    Args:
        tag_counts: Dict mapping tag names to article counts.

    Returns:
        Markdown overview with category table.
    """
    total = sum(tag_counts.values())
    lines = [
        f"# Medium Articles Overview ({total} articles)\n",
        "| Category | Count |",
        "|----------|-------|",
    ]

    for tag in sorted(tag_counts.keys()):
        title = tag.replace("-", " ").title()
        lines.append(f"| {title} | {tag_counts[tag]} |")

    return "\n".join(lines) + "\n"


class ArticlePublisher:
    """Publishes summary cards and indexes to the context hub repo.

    Uses a separate ETL clone to avoid conflicts with the agent's
    ContextHub instance.

    Author: Leif Naess
    """

    def __init__(self, repo_url: str, clone_path: str) -> None:
        self._repo_url = repo_url
        self._clone_path = Path(clone_path)
        self._repo: git.Repo | None = None

    def _ensure_repo(self) -> git.Repo:
        """Clone or open the ETL repo.

        Author: Leif Naess

        Returns:
            GitPython Repo instance.
        """
        if self._repo is not None:
            return self._repo

        if (self._clone_path / ".git").exists():
            self._repo = git.Repo(self._clone_path)
            origin = self._repo.remotes.origin
            origin.pull()
            logger.info("Pulled latest from %s", self._repo_url)
        else:
            self._clone_path.mkdir(parents=True, exist_ok=True)
            self._repo = git.Repo.clone_from(self._repo_url, self._clone_path)
            logger.info("Cloned %s to %s", self._repo_url, self._clone_path)

        return self._repo

    def publish_articles(
        self,
        articles: list[Article],
        index_articles: dict[str, list[Article]],
    ) -> list[tuple[int, str]]:
        """Write summary cards and indexes to 2-areas/{primary_tag}/.

        Articles are grouped by primary_tag (which maps to a context hub
        area directory). Each area gets an INDEX.md listing its articles.

        Author: Leif Naess

        Args:
            articles: Articles with completed summarization. Only these get
                summary cards written.
            index_articles: Area name -> *every* article in that area, used to
                rebuild the indexes. Indexes are rewritten wholesale, so this
                must not be the published batch grouped by area -- that
                truncates each index to the batch.

        Returns:
            List of (article_id, hub_file_path) tuples for DB update.
        """
        self._ensure_repo()
        areas_dir = self._clone_path / "2-areas"

        # Group by area (primary_tag)
        by_area: dict[str, list[Article]] = {}
        for article in articles:
            area = article.primary_tag or "innovation"
            by_area.setdefault(area, []).append(article)

        results: list[tuple[int, str]] = []

        # Write summary cards per area
        for area, area_articles in by_area.items():
            area_dir = areas_dir / area
            area_dir.mkdir(parents=True, exist_ok=True)

            # Slugs are assigned across the whole area, not the batch, so a
            # card's filename matches what the index will link to.
            slugs = resolve_area_slugs(index_articles.get(area, area_articles))

            for article in area_articles:
                old_path = article.hub_file_path
                rel_path = f"2-areas/{area}/{slugs[article.id]}.md"

                if old_path and old_path != rel_path:
                    old_full = self._clone_path / old_path
                    if old_full.exists():
                        old_full.unlink()
                        logger.info("Removed orphan: %s", old_path)

                card = generate_summary_card(article)
                (self._clone_path / rel_path).write_text(card, encoding="utf-8")
                results.append((article.id, rel_path))

        # Rewrite each touched area's index from the FULL area set, never from
        # `articles` -- see write_area_indexes for why.
        self.write_area_indexes(index_articles)

        return results

    def write_area_indexes(self, by_area: dict[str, list[Article]]) -> dict[str, int]:
        """Rewrite INDEX.md (and its shards) for each area from the full area set.

        Every value in ``by_area`` must be *all* of that area's articles, not
        the subset being published in this run. Each area's index is rewritten
        wholesale and its ``INDEX-*.md`` shards are deleted first, so passing a
        partial list silently truncates the index to whatever was passed.

        Author: Leif Naess

        Args:
            by_area: Area name -> every article belonging to that area.

        Returns:
            Area name -> number of articles indexed, for areas that exist in
            the clone. Areas with no directory are skipped.
        """
        areas_dir = self._clone_path / "2-areas"
        area_counts: dict[str, int] = {}

        for area, area_articles in by_area.items():
            area_dir = areas_dir / area
            if not area_dir.exists():
                logger.warning("Skipping index for %s: directory missing in hub clone", area)
                continue

            # Remove old sub-index files before regenerating
            for old_idx in area_dir.glob("INDEX-*.md"):
                old_idx.unlink()

            slugs = resolve_area_slugs(area_articles)
            index_content = generate_category_index(area, area_articles, slugs)
            (area_dir / "INDEX.md").write_text(index_content, encoding="utf-8")

            # Write sub-index files for large areas
            if len(area_articles) > MAX_INDEX_ENTRIES:
                sorted_articles = sorted(area_articles, key=_article_sort_key)
                chunks = _split_alphabetical(sorted_articles)
                for label, chunk in chunks:
                    sub_content = generate_sub_index(area, label, chunk, slugs)
                    filename = f"INDEX-{label.lower()}.md"
                    (area_dir / filename).write_text(sub_content, encoding="utf-8")

            area_counts[area] = len(area_articles)

        return area_counts

    def commit_and_push(self, message: str) -> None:
        """Stage all changes, commit, and push.

        Author: Leif Naess

        Args:
            message: Commit message.
        """
        repo = self._ensure_repo()
        repo.git.add(A=True)

        if not repo.is_dirty() and not repo.untracked_files:
            logger.info("No changes to commit")
            return

        repo.index.commit(message)
        origin = repo.remotes.origin
        origin.push()
        logger.info("Pushed to %s: %s", self._repo_url, message)
