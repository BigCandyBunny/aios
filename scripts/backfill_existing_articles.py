"""Backfill 100 already-downloaded Medium articles into PostgreSQL.

One-time script to validate the articles schema with real data.
Reads markdown files from data/context-hub/medium-articles/, parses
YAML frontmatter (title, source URL), and inserts into the articles table.

Usage:
    uv run python scripts/backfill_existing_articles.py

Author: Leif Naess
"""

import asyncio
import logging
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models.article import ArticleSource, DownloadStatus
from aios.services.article_repository import (
    compute_url_hash,
    get_by_url_hash,
    update_download_result,
    upsert_from_bookmark,
)

logger = logging.getLogger(__name__)

ARTICLES_DIR = Path("data/context-hub/medium-articles")


def _parse_frontmatter(content: str) -> tuple[str, str, str]:
    """Parse YAML frontmatter from a downloaded article markdown file.

    Author: Leif Naess

    Args:
        content: Full file content including frontmatter.

    Returns:
        Tuple of (title, source_url, body) where body is the content
        after the frontmatter block.

    Raises:
        ValueError: If frontmatter delimiters are not found.
    """
    match = re.match(r"^---\n(.*?)\n---\n(.*)", content, re.DOTALL)
    if not match:
        raise ValueError("No YAML frontmatter found")

    frontmatter = match.group(1)
    body = match.group(2).strip()

    title = "Untitled"
    source_url = ""

    for line in frontmatter.split("\n"):
        if line.startswith("title:"):
            # Strip quotes: title: "Some Title"
            title = line[6:].strip().strip('"')
        elif line.startswith("source:"):
            source_url = line[7:].strip()

    return title, source_url, body


def _slugify(text: str) -> str:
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


async def backfill() -> None:
    """Import existing downloaded articles into PostgreSQL.

    Author: Leif Naess
    """
    load_dotenv()
    settings = Settings()  # type: ignore[call-arg]
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    md_files = sorted(ARTICLES_DIR.glob("*.md"))
    if not md_files:
        print(f"No .md files found in {ARTICLES_DIR}")
        sys.exit(1)

    print(f"Found {len(md_files)} article files to backfill\n")

    inserted = 0
    skipped = 0
    errors = 0

    async with session_factory() as session:
        for filepath in md_files:
            try:
                content = filepath.read_text(encoding="utf-8")
                title, source_url, body = _parse_frontmatter(content)

                if not source_url:
                    print(f"  Skip (no source URL): {filepath.name}")
                    errors += 1
                    continue

                url_hash = compute_url_hash(source_url)
                existing = await get_by_url_hash(session, url_hash)
                if existing:
                    skipped += 1
                    continue

                article = await upsert_from_bookmark(
                    session,
                    source_url=source_url,
                    url_hash=url_hash,
                    source_file="medium-bookmarks-0001.html",
                    source=ArticleSource.MEDIUM,
                )

                slug = _slugify(title)
                if not slug:
                    slug = filepath.stem[:80]

                word_count = len(body.split())

                await update_download_result(
                    session,
                    article.id,
                    raw_markdown=body,
                    title=title,
                    slug=slug,
                    word_count=word_count,
                    is_paywalled=False,
                    download_status=DownloadStatus.COMPLETED,
                )

                inserted += 1

            except Exception:
                logger.exception("Error processing %s", filepath.name)
                errors += 1

        await session.commit()

    await engine.dispose()
    print(f"\nDone: {inserted} inserted, {skipped} skipped (duplicates), {errors} errors")


if __name__ == "__main__":
    asyncio.run(backfill())
