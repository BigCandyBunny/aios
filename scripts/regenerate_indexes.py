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
from pathlib import Path

from sqlalchemy import select

from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models.article import Article
from aios.services.article_publisher import (
    MAX_INDEX_ENTRIES,
    ArticlePublisher,
    _article_sort_key,
    _split_alphabetical,
    generate_category_index,
    generate_sub_index,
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
    areas_dir = Path(publisher._clone_path) / "2-areas"  # noqa: SLF001

    by_area: dict[str, list[Article]] = {}
    for article in articles:
        area = article.primary_tag or "innovation"
        by_area.setdefault(area, []).append(article)

    rewritten = 0
    for area, area_articles in by_area.items():
        area_dir = areas_dir / area
        if not area_dir.exists():
            print(f"  skip: {area} (directory missing in hub clone)")
            continue

        for old_idx in area_dir.glob("INDEX-*.md"):
            old_idx.unlink()

        index_content = generate_category_index(area, area_articles)
        (area_dir / "INDEX.md").write_text(index_content, encoding="utf-8")

        if len(area_articles) > MAX_INDEX_ENTRIES:
            sorted_articles = sorted(area_articles, key=_article_sort_key)
            for label, chunk in _split_alphabetical(sorted_articles):
                sub_content = generate_sub_index(area, label, chunk)
                (area_dir / f"INDEX-{label.lower()}.md").write_text(sub_content, encoding="utf-8")

        rewritten += 1
        print(f"  rewrote: 2-areas/{area}/INDEX.md ({len(area_articles)} articles)")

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
