"""Realign hub card filenames with the canonical slug map.

Card filenames used to have three independent derivations — the publisher's
collision handling, the index generator's ``slugify(header)``, and the stored
``hub_file_path``. They disagreed whenever two headers in one area slugified
alike, so an index entry could dangle or, worse, resolve to a *different*
article's card. :func:`~aios.services.article_publisher.resolve_area_slugs` is
now the single source of truth, but hubs written before that fix still carry
cards under slugs nobody can derive again.

This script reconciles an existing hub with the canonical map:

- writes the canonical card for any article missing one on disk
- rewrites ``hub_file_path`` rows that disagree with the canonical path
- reports, but never deletes, card files no article claims

Deletion is deliberately left to a human: an unreferenced card is the only
copy of its content, and a wrong ``primary_tag`` can make a perfectly good
card look unclaimed.

Run the dry run first, then ``--apply``, then regenerate the indexes so the
links pick up the repaired filenames:

    uv run python scripts/repair_slugs.py
    uv run python scripts/repair_slugs.py --apply
    uv run python scripts/regenerate_indexes.py --push

Idempotent: a second run over a repaired hub reports zeroes.

Author: Leif Naess
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from sqlalchemy import select

from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models.article import Article
from aios.services.article_publisher import generate_summary_card, resolve_area_slugs


async def repair(settings: Settings, *, apply: bool) -> tuple[int, int, int]:
    """Reconcile the hub clone with the canonical slug map.

    Author: Leif Naess

    Args:
        settings: Application settings (provides DB URL and hub clone path).
        apply: When True, write the changes. Otherwise report only.

    Returns:
        Tuple of (cards written, hub_file_path rows realigned, unclaimed files).
    """
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    written = repathed = unclaimed = 0

    try:
        async with session_factory() as session:
            stmt = select(Article).where(Article.synced_to_hub.is_(True))
            result = await session.execute(stmt)
            articles = list(result.scalars().all())

            by_area: dict[str, list[Article]] = {}
            for article in articles:
                by_area.setdefault(article.primary_tag or "innovation", []).append(article)

            clone_path = Path(settings.context_hub_etl_clone_path)
            areas_dir = clone_path / "2-areas"

            for area, area_articles in sorted(by_area.items()):
                area_dir = areas_dir / area
                if not area_dir.exists():
                    print(f"  skip: {area} (directory missing in hub clone)")
                    continue

                canonical = resolve_area_slugs(area_articles)
                expected = {canonical[a.id] for a in area_articles}

                for article in area_articles:
                    rel_path = f"2-areas/{area}/{canonical[article.id]}.md"

                    if not (clone_path / rel_path).exists():
                        if apply:
                            (clone_path / rel_path).write_text(
                                generate_summary_card(article), encoding="utf-8"
                            )
                        written += 1

                    if article.hub_file_path != rel_path:
                        if apply:
                            article.hub_file_path = rel_path
                        repathed += 1

                for path in area_dir.glob("*.md"):
                    if not path.name.startswith("INDEX") and path.stem not in expected:
                        unclaimed += 1

            if apply:
                await session.commit()
    finally:
        await engine.dispose()

    return written, repathed, unclaimed


def main() -> None:
    """Parse arguments and run the repair.

    Author: Leif Naess
    """
    parser = argparse.ArgumentParser(description="Realign hub cards with canonical slugs.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the changes (default is a dry run)",
    )
    args = parser.parse_args()

    settings = Settings()  # type: ignore[call-arg]
    written, repathed, unclaimed = asyncio.run(repair(settings, apply=args.apply))

    verb = "Wrote" if args.apply else "Would write"
    realigned = "Realigned" if args.apply else "Would realign"
    print(f"\n{verb} missing canonical cards: {written}")
    print(f"{realigned} hub_file_path rows:   {repathed}")
    print(f"Unclaimed card files (left in place, review manually): {unclaimed}")

    if not args.apply and (written or repathed):
        print("\n(dry run — pass --apply to write)")
    elif args.apply:
        print("\nNow run: uv run python scripts/regenerate_indexes.py --push")


if __name__ == "__main__":
    main()
