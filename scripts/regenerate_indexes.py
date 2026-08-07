"""One-shot regeneration of every area's INDEX.md to embed [#N] markers.

Slice 5 of the article summary tiering work changed the INDEX.md entry
shape from ``- [header](slug.md) -- Type: ...`` to
``- [header](slug.md) [#N] -- Type: ...`` so the chat / task agent can
chain ``read_context`` to ``get_article_summary(article_id)``. Existing
INDEX.md files in the context hub repo are stale until rewritten — the
``sync_hub`` Beat task only re-emits indexes for areas that gain new
articles, so without this script most areas would stay on the old
format for weeks.

Touches INDEX.md and INDEX-*.md only — per-article summary cards are
left alone (no surrogate touches, no spurious diff churn).

Usage:
    uv run python scripts/regenerate_indexes.py [--push]

Author: Leif Naess
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import select

from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models.article import Article
from aios.services.article_publisher import (
    ArticlePublisher,
)


async def regenerate_all(settings: Settings, *, push: bool) -> int:
    """Rewrite every area's INDEX.md from the current articles table.

    Author: Leif Naess

    Args:
        settings: Application settings (provides DB URL and hub config).
        push: When True, commit and push the rewritten indexes.

    Returns:
        Number of areas whose INDEX.md was rewritten.
    """
    if not settings.context_hub_repo_url:
        print("Error: CONTEXT_HUB_REPO_URL not set in .env")
        sys.exit(1)

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    publisher = ArticlePublisher(
        repo_url=settings.context_hub_repo_url,
        clone_path=settings.context_hub_etl_clone_path,
    )

    try:
        async with session_factory() as session:
            stmt = select(Article).where(Article.synced_to_hub.is_(True))
            result = await session.execute(stmt)
            articles = list(result.scalars().all())
    finally:
        await engine.dispose()

    if not articles:
        print("No synced articles found — nothing to regenerate")
        return 0

    publisher._ensure_repo()  # noqa: SLF001 — script intentionally drives the publisher

    by_area: dict[str, list[Article]] = {}
    for article in articles:
        area = article.primary_tag or "innovation"
        by_area.setdefault(area, []).append(article)

    # Same writer the publisher uses, so the two can't drift apart again.
    area_counts = publisher.write_area_indexes(by_area)

    for area, count in sorted(area_counts.items()):
        print(f"  rewrote: 2-areas/{area}/INDEX.md ({count} articles)")
    for area in sorted(set(by_area) - set(area_counts)):
        print(f"  skip: {area} (directory missing in hub clone)")

    rewritten = len(area_counts)

    if push:
        publisher.commit_and_push("Regenerate INDEX.md with [#N] article-id markers (slice 5)")
    else:
        print("\n(dry run — pass --push to commit and push)")

    return rewritten


def main() -> None:
    """CLI entry point.

    Author: Leif Naess
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--push",
        action="store_true",
        help="Commit and push the rewritten indexes (omit for dry-run)",
    )
    args = parser.parse_args()

    settings = Settings()  # type: ignore[call-arg]
    count = asyncio.run(regenerate_all(settings, push=args.push))
    print(f"\nRewrote INDEX.md in {count} area(s).")


if __name__ == "__main__":
    main()
