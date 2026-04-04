"""CLI orchestrator for Medium article ingestion pipeline.

Subcommands:
    download   — Register bookmark URLs and download pending articles
    summarize  — Summarize downloaded articles via Ollama
    generate   — Write summary cards and INDEX.md to context hub
    push       — Commit and push hub changes to GitHub
    status     — Show pipeline status counts

Usage:
    uv run python scripts/ingest_medium.py download [--limit N] [--retry-failed]
    uv run python scripts/ingest_medium.py summarize [--limit N] [--batch-size 50]
    uv run python scripts/ingest_medium.py generate [--limit N]
    uv run python scripts/ingest_medium.py push
    uv run python scripts/ingest_medium.py status

Author: Leif Naess
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models.article import SummarizeStatus
from aios.services.article_publisher import ArticlePublisher
from aios.services.article_recategorizer import batch_recategorize
from aios.services.article_repository import (
    get_pending_summarization,
    get_pending_sync,
    get_status_counts,
    mark_synced,
    update_summarization_result,
)
from aios.services.article_scraper import (
    build_medium_cookies,
    download_pending_articles,
    ingest_bookmark_files,
)
from aios.services.article_summarizer import (
    SummarizationResult,
    batch_summarize,
)
from aios.services.model_router import ModelRouter
from aios.services.ollama import OllamaError

logger = logging.getLogger(__name__)


async def cmd_download(settings: Settings, args: argparse.Namespace) -> None:
    """Register bookmark URLs and download pending articles.

    Author: Leif Naess

    Args:
        settings: Application settings.
        args: Parsed CLI arguments.
    """
    if not settings.medium_sid:
        print("Error: MEDIUM_SID not set in .env")
        sys.exit(1)

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            # Step 1: Register URLs from bookmark files
            bookmarks_dir = Path(settings.medium_bookmarks_dir)
            if bookmarks_dir.exists():
                print(f"Scanning bookmark files in {bookmarks_dir}...")
                registered, dup, non_medium = await ingest_bookmark_files(session, bookmarks_dir)
                print(
                    f"Registered: {registered} new, "
                    f"{dup} duplicates skipped, "
                    f"{non_medium} non-medium.com skipped\n"
                )
            else:
                print(f"Bookmarks dir not found: {bookmarks_dir}, skipping registration\n")

            # Step 2: Download pending articles
            cookies = build_medium_cookies(
                sid=settings.medium_sid,
                uid=settings.medium_uid,
                cf_clearance=settings.medium_cf_clearance,
                cfuvid=settings.medium_cfuvid,
            )
            print(f"Loaded {len(cookies)} Medium cookies")

            downloaded, failed, paywalled = await download_pending_articles(
                session,
                cookies=cookies,
                limit=args.limit,
                retry_failed=args.retry_failed,
            )
            print(f"\nDownload complete: {downloaded} OK, {failed} failed, {paywalled} paywalled")
    finally:
        await engine.dispose()


async def cmd_summarize(settings: Settings, args: argparse.Namespace) -> None:
    """Summarize downloaded articles via Ollama.

    Author: Leif Naess

    Args:
        settings: Application settings.
        args: Parsed CLI arguments.
    """
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    router = ModelRouter.from_settings(settings)

    total_success = 0
    total_fail = 0
    batch_size = args.batch_size
    limit = args.limit if args.limit > 0 else 100000

    try:
        while total_success + total_fail < limit:
            remaining = min(batch_size, limit - total_success - total_fail)

            async with session_factory() as session:
                articles = await get_pending_summarization(session, limit=remaining)

            if not articles:
                break

            print(
                f"\nBatch: {len(articles)} articles "
                f"(total processed so far: {total_success + total_fail})"
            )

            # Build (id, title, markdown) tuples
            batch = [(a.id, a.title, a.raw_markdown or "") for a in articles]

            # Callback to persist each result immediately
            async def on_result(article_id: int, result: SummarizationResult) -> None:
                async with session_factory() as sess:
                    if result.success:
                        await update_summarization_result(
                            sess,
                            article_id,
                            header=result.header,
                            abstract_line1=result.abstract_line1,
                            abstract_line2=result.abstract_line2,
                            abstract_line3=result.abstract_line3,
                            primary_tag=result.primary_tag,
                            summarize_status=SummarizeStatus.COMPLETED,
                        )
                    else:
                        await update_summarization_result(
                            sess,
                            article_id,
                            header=result.header,
                            abstract_line1=result.abstract_line1,
                            abstract_line2=result.abstract_line2,
                            abstract_line3=result.abstract_line3,
                            primary_tag=result.primary_tag,
                            summarize_status=SummarizeStatus.FAILED,
                            error_message=result.error,
                        )
                    await sess.commit()

            try:
                successes, failures = await batch_summarize(router, batch, on_result=on_result)
                total_success += successes
                total_fail += failures
            except OllamaError:
                print(
                    "\nOllama unavailable — halting summarization. "
                    "Check Ollama service and re-run."
                )
                break

        print(f"\nSummarization complete: {total_success} OK, {total_fail} failed")
    finally:
        await engine.dispose()


async def cmd_recategorize(settings: Settings, args: argparse.Namespace) -> None:
    """Re-categorize articles into context hub areas via Ollama.

    Author: Leif Naess

    Args:
        settings: Application settings.
        args: Parsed CLI arguments.
    """
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    router = ModelRouter.from_settings(settings)

    limit = args.limit if args.limit > 0 else 100000
    batch_size = args.batch_size

    total_success = 0
    total_fail = 0

    try:
        while total_success + total_fail < limit:
            remaining = min(batch_size, limit - total_success - total_fail)

            async with session_factory() as session:
                from sqlalchemy import select

                from aios.models.article import Article, SummarizeStatus

                stmt = (
                    select(Article)
                    .where(Article.summarize_status == SummarizeStatus.COMPLETED)
                    .order_by(Article.id)
                    .offset(total_success + total_fail)
                    .limit(remaining)
                )
                result = await session.execute(stmt)
                articles = list(result.scalars().all())

            if not articles:
                break

            print(
                f"\nBatch: {len(articles)} articles "
                f"(total processed: {total_success + total_fail})"
            )

            async def on_result(article_id: int, area: str) -> None:
                async with session_factory() as sess:
                    from sqlalchemy import update

                    from aios.models.article import Article

                    stmt = (
                        update(Article)
                        .where(Article.id == article_id)
                        .values(primary_tag=area, synced_to_hub=False)
                    )
                    await sess.execute(stmt)
                    await sess.commit()

            try:
                successes, failures = await batch_recategorize(
                    router, articles, on_result=on_result
                )
                total_success += successes
                total_fail += failures
            except OllamaError:
                print(
                    "\nOllama unavailable — halting recategorization. "
                    "Check Ollama service and re-run."
                )
                break

        print(f"\nRecategorization complete: {total_success} OK, {total_fail} failed")
    finally:
        await engine.dispose()


async def cmd_generate(settings: Settings, args: argparse.Namespace) -> None:
    """Write summary cards and INDEX.md to the context hub.

    Author: Leif Naess

    Args:
        settings: Application settings.
        args: Parsed CLI arguments.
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

    limit = args.limit if args.limit > 0 else 100000

    try:
        async with session_factory() as session:
            articles = await get_pending_sync(session, limit=limit)

        if not articles:
            print("No articles pending sync")
            return

        print(f"Generating summary cards for {len(articles)} articles...")
        results = publisher.publish_articles(articles)

        async with session_factory() as session:
            for article_id, hub_path in results:
                await mark_synced(session, article_id, hub_path)
            await session.commit()

        print(f"Generated {len(results)} summary cards")
    finally:
        await engine.dispose()


async def cmd_push(settings: Settings, _args: argparse.Namespace) -> None:
    """Commit and push hub changes to GitHub.

    Author: Leif Naess

    Args:
        settings: Application settings.
        _args: Parsed CLI arguments (unused).
    """
    if not settings.context_hub_repo_url:
        print("Error: CONTEXT_HUB_REPO_URL not set in .env")
        sys.exit(1)

    publisher = ArticlePublisher(
        repo_url=settings.context_hub_repo_url,
        clone_path=settings.context_hub_etl_clone_path,
    )
    publisher.commit_and_push("Update Medium article summary cards and indexes")
    print("Pushed to GitHub")


async def cmd_status(settings: Settings, _args: argparse.Namespace) -> None:
    """Show pipeline status counts.

    Author: Leif Naess

    Args:
        settings: Application settings.
        _args: Parsed CLI arguments (unused).
    """
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            counts = await get_status_counts(session)

        print("Article Pipeline Status")
        print("=" * 40)
        print(f"  Total articles:          {counts['total']}")
        print()
        print("Download:")
        print(f"  Pending:                 {counts['download_pending']}")
        print(f"  Completed:               {counts['download_completed']}")
        print(f"  Paywalled:               {counts['download_paywalled']}")
        print(f"  Skipped (non-medium):    {counts['download_skipped']}")
        print(f"  Failed:                  {counts['download_failed']}")
        print()
        print("Summarization:")
        print(f"  Pending:                 {counts['summarize_pending']}")
        print(f"  Completed:               {counts['summarize_completed']}")
        print(f"  Failed:                  {counts['summarize_failed']}")
        print()
        print(f"Synced to hub:             {counts['synced']}")
    finally:
        await engine.dispose()


def main() -> None:
    """Parse arguments and dispatch to subcommand.

    Author: Leif Naess
    """
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Medium article ingestion pipeline",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # download
    dl_parser = subparsers.add_parser("download", help="Register and download articles")
    dl_parser.add_argument("--limit", type=int, default=0, help="Max articles to download (0=all)")
    dl_parser.add_argument(
        "--retry-failed", action="store_true", help="Also retry previously failed downloads"
    )

    # summarize
    sum_parser = subparsers.add_parser(
        "summarize", help="Summarize downloaded articles via Ollama"
    )
    sum_parser.add_argument(
        "--limit", type=int, default=0, help="Max articles to summarize (0=all)"
    )
    sum_parser.add_argument("--batch-size", type=int, default=50, help="Articles per batch")

    # recategorize
    recat_parser = subparsers.add_parser(
        "recategorize", help="Re-classify articles into context hub areas via Ollama"
    )
    recat_parser.add_argument(
        "--limit", type=int, default=0, help="Max articles to recategorize (0=all)"
    )
    recat_parser.add_argument("--batch-size", type=int, default=200, help="Articles per batch")

    # generate
    gen_parser = subparsers.add_parser(
        "generate", help="Write summary cards and INDEX.md to context hub"
    )
    gen_parser.add_argument(
        "--limit", type=int, default=0, help="Max articles to generate (0=all)"
    )

    # push
    subparsers.add_parser("push", help="Commit and push hub changes to GitHub")

    # status
    subparsers.add_parser("status", help="Show pipeline status counts")

    args = parser.parse_args()
    settings = Settings()  # type: ignore[call-arg]

    commands = {
        "download": cmd_download,
        "summarize": cmd_summarize,
        "recategorize": cmd_recategorize,
        "generate": cmd_generate,
        "push": cmd_push,
        "status": cmd_status,
    }

    asyncio.run(commands[args.command](settings, args))


if __name__ == "__main__":
    main()
