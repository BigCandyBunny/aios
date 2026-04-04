"""Backfill Notion export into PostgreSQL.

One-time script to ingest a Notion database export (markdown files
from Inbox/) into the articles table. Deduplicates against existing
Medium articles by URL hash.

Usage:
    uv run python scripts/backfill_notion_export.py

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
from aios.services.article_scraper import normalize_url, slugify

logger = logging.getLogger(__name__)

EXPORT_DIR = Path("data/Notion_Export_04042026/Inbox")

# Regex to extract the Notion page ID from filename
# e.g., "Article Title 1ee4f32b7d1781d7a440f7c203c469cf.md"
PAGE_ID_RE = re.compile(r"([0-9a-f]{32})\.md$")


def _extract_page_id(filepath: Path) -> str:
    """Extract the Notion page ID from a filename.

    Author: Leif Naess

    Args:
        filepath: Path to the markdown file.

    Returns:
        32-char hex page ID, or empty string if not found.
    """
    match = PAGE_ID_RE.search(filepath.name)
    return match.group(1) if match else ""


def _parse_notion_md(content: str) -> tuple[str, str, str, str]:
    """Parse a Notion export markdown file.

    Extracts the title (first H1), URL, Created date, and body content.
    The metadata block (Created, Updated, URL, Tags) appears between the
    first H1 and the second H1 or content start.

    Author: Leif Naess

    Args:
        content: Full file content.

    Returns:
        Tuple of (title, url, created, body).
    """
    lines = content.split("\n")
    title = ""
    url = ""
    created = ""
    body_start = 0

    for i, line in enumerate(lines):
        stripped = line.strip()

        if not title and stripped.startswith("# "):
            title = stripped[2:].strip()
            continue

        if stripped.startswith("Created:"):
            created = stripped[8:].strip()
            continue
        if stripped.startswith("Updated:"):
            continue
        if stripped.startswith("URL:"):
            url = stripped[4:].strip()
            continue
        if stripped.startswith("Tags:"):
            continue

        # First non-metadata, non-empty line after title marks body start
        if (
            title
            and stripped
            and not stripped.startswith(("Created:", "Updated:", "URL:", "Tags:"))
        ):
            body_start = i
            break

    body = "\n".join(lines[body_start:]).strip()
    return title, url, created, body


async def backfill() -> None:
    """Import Notion export into PostgreSQL.

    Author: Leif Naess
    """
    load_dotenv()
    settings = Settings()  # type: ignore[call-arg]
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    if not EXPORT_DIR.exists():
        print(f"Export directory not found: {EXPORT_DIR}")
        sys.exit(1)

    md_files = sorted(EXPORT_DIR.glob("*.md"))
    print(f"Found {len(md_files)} Notion files to process\n")

    inserted = 0
    skipped_dup = 0
    skipped_empty = 0
    errors = 0

    async with session_factory() as session:
        for filepath in md_files:
            try:
                content = filepath.read_text(encoding="utf-8")
                title, url, created, body = _parse_notion_md(content)

                if not title:
                    title = filepath.stem[:200]

                if not body or len(body) < 50:
                    skipped_empty += 1
                    continue

                page_id = _extract_page_id(filepath)

                # Determine dedup URL
                if url:
                    normalized = normalize_url(url)
                    dedup_url = normalized
                else:
                    # No URL — use a synthetic one based on page ID
                    dedup_url = (
                        f"notion://inbox/{page_id}"
                        if page_id
                        else f"notion://inbox/{filepath.stem}"
                    )

                url_hash = compute_url_hash(dedup_url)

                existing = await get_by_url_hash(session, url_hash)
                if existing:
                    skipped_dup += 1
                    continue

                article = await upsert_from_bookmark(
                    session,
                    source_url=dedup_url,
                    url_hash=url_hash,
                    source_file=filepath.name,
                    source=ArticleSource.NOTION,
                )

                # Set source_id to Notion page ID
                if page_id:
                    from sqlalchemy import update as sql_update

                    from aios.models.article import Article

                    stmt = (
                        sql_update(Article)
                        .where(Article.id == article.id)
                        .values(source_id=page_id)
                    )
                    await session.execute(stmt)

                slug = slugify(title)
                if not slug:
                    slug = f"notion-{page_id[:12]}" if page_id else f"notion-{article.id}"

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
    print(
        f"Done: {inserted} inserted, {skipped_dup} duplicates, "
        f"{skipped_empty} empty/short, {errors} errors"
    )


if __name__ == "__main__":
    asyncio.run(backfill())
