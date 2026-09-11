"""CLI orchestrator for Medium article ingestion pipeline.

Subcommands:
    download        — Register bookmark URLs and download pending articles
    summarize       — Summarize downloaded articles via Ollama
    recategorize    — Re-classify articles into context hub areas via Ollama
    reading-list    — Scrape Medium reading list page for new articles
    bootstrap-state — Build/update state file from bookmark exports, report delta
    generate        — Write summary cards and INDEX.md to context hub
    push            — Commit and push hub changes to GitHub
    status          — Show pipeline status counts

Usage:
    uv run python scripts/ingest_medium.py download [--limit N] [--retry-failed]
    uv run python scripts/ingest_medium.py summarize [--limit N] [--batch-size 50]
    uv run python scripts/ingest_medium.py recategorize [--limit N] [--batch-size 200]
    uv run python scripts/ingest_medium.py reading-list [--scroll-limit 100]
    uv run python scripts/ingest_medium.py bootstrap-state [--extra-html F ...] [--register]
    uv run python scripts/ingest_medium.py generate [--limit N]
    uv run python scripts/ingest_medium.py push
    uv run python scripts/ingest_medium.py status

Reading List Workflow:
    Medium's "Download your information" (Settings > Security) exports your
    full reading list as numbered bookmark HTML files (bookmarks-NNNN.html).
    These are the authoritative source for your reading list URLs.

    1. Export from Medium and place files in data/bookmarks/
    2. Run ``bootstrap-state`` to diff against the previous state file:
       - Reports how many new articles were added since the last export
       - Lists every new URL
       - With ``--register``, queues new articles for download/summarize/publish
    3. The state file (data/medium_reading_list.bin) is a pickled frozenset
       of all known normalized URLs — updated atomically after each run.

    The ``reading-list`` command is a supplement that scrapes the live
    Medium reading list page (requires cookies) for quick checks between
    full exports.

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
    build_index_articles,
    get_pending_summarization,
    get_pending_sync,
    get_status_counts,
    mark_synced,
    update_summarization_result,
)
from aios.services.article_scraper import (
    build_medium_cookies,
    download_pending_articles,
    extract_reading_list_urls,
    extract_urls_from_bookmarks,
    ingest_bookmark_files,
    load_known_urls,
    normalize_url,
    register_new_urls,
    save_known_urls,
    scrape_reading_list_urls,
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
    threshold = settings.summary_expanded_word_threshold
    expanded_model = settings.model_route_summarize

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

            # Build (id, title, markdown, expanded) tuples -- the expanded flag
            # is per-article, derived from word_count as in the Beat task.
            batch = [
                (a.id, a.title, a.raw_markdown or "", (a.word_count or 0) > threshold)
                for a in articles
            ]

            # Callback to persist each result immediately
            async def on_result(article_id: int, result: SummarizationResult) -> None:
                async with session_factory() as sess:
                    status = (
                        SummarizeStatus.COMPLETED if result.success else SummarizeStatus.FAILED
                    )
                    model_tag = expanded_model if result.summary_expanded is not None else None
                    await update_summarization_result(
                        sess,
                        article_id,
                        header=result.header,
                        abstract_line1=result.abstract_line1,
                        abstract_line2=result.abstract_line2,
                        abstract_line3=result.abstract_line3,
                        primary_tag=result.primary_tag,
                        summarize_status=status,
                        error_message=result.error if not result.success else None,
                        summary_expanded=result.summary_expanded,
                        summary_expanded_model=model_tag,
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
        await router.aclose()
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
        await router.aclose()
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

            # Indexes are rewritten wholesale -- hand over each touched area's
            # full membership, not just this batch.
            index_articles = await build_index_articles(session, articles)

        print(f"Generating summary cards for {len(articles)} articles...")
        results = publisher.publish_articles(articles, index_articles)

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


async def cmd_reading_list(settings: Settings, args: argparse.Namespace) -> None:
    """Scrape the Medium reading list page and register new articles.

    Uses a binary state file to track previously seen URLs.  Only new
    URLs (current set minus previous set) are registered in the database.

    Author: Leif Naess

    Args:
        settings: Application settings.
        args: Parsed CLI arguments.
    """
    if not settings.medium_sid:
        print("Error: MEDIUM_SID not set in .env")
        sys.exit(1)

    state_path = Path(settings.medium_reading_list_state)
    previous = load_known_urls(state_path)
    print(f"Loaded {len(previous)} known URLs from state file")

    cookies = build_medium_cookies(
        sid=settings.medium_sid,
        uid=settings.medium_uid,
        cf_clearance=settings.medium_cf_clearance,
        cfuvid=settings.medium_cfuvid,
    )

    print("Scraping Medium reading list page...")
    current = await scrape_reading_list_urls(cookies, scroll_limit=args.scroll_limit)

    if not current:
        print("No URLs extracted — check cookies or page structure")
        return

    new_urls = current - previous
    print(f"Found {len(current)} total URLs, {len(new_urls)} new")

    if not new_urls:
        print("No new articles to register")
        save_known_urls(state_path, frozenset(current))
        return

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            registered, skipped = await register_new_urls(session, new_urls)
        print(f"Registered {registered} articles, {skipped} non-medium skipped")
    finally:
        await engine.dispose()

    save_known_urls(state_path, frozenset(current))
    print(f"State file updated: {state_path}")


async def cmd_bootstrap_state(settings: Settings, args: argparse.Namespace) -> None:
    """Build the binary state file from bookmark HTML exports and report delta.

    Extracts all URLs from the bookmark files directory (and optional
    extra HTML files), compares against the previous state file, reports
    new articles, optionally registers them in the database, then updates
    the state file.

    Author: Leif Naess

    Args:
        settings: Application settings.
        args: Parsed CLI arguments.
    """
    bookmarks_dir = Path(settings.medium_bookmarks_dir)
    if not bookmarks_dir.exists():
        print(f"Error: bookmarks dir not found: {bookmarks_dir}")
        sys.exit(1)

    bookmark_files = sorted(bookmarks_dir.glob("bookmarks-*.html"))
    if not bookmark_files:
        print(f"No bookmark files found in {bookmarks_dir}")
        sys.exit(1)

    # Collect all URLs from bookmark exports
    all_urls: set[str] = set()
    for bf in bookmark_files:
        urls = extract_urls_from_bookmarks(bf)
        for url in urls:
            all_urls.add(normalize_url(url))

    print(f"Bookmark files: {len(bookmark_files)} -> {len(all_urls)} unique URLs")

    # Optionally include extra HTML files (e.g. saved reading list page)
    for extra in args.extra_html:
        extra_path = Path(extra)
        if not extra_path.exists():
            print(f"Warning: extra file not found: {extra_path}")
            continue
        html = extra_path.read_text(encoding="utf-8")
        extra_urls = extract_reading_list_urls(html)
        before = len(all_urls)
        all_urls.update(extra_urls)
        added = len(all_urls) - before
        print(f"Extra HTML {extra_path.name}: {len(extra_urls)} URLs, {added} new")

    # Compare against previous state
    state_path = Path(settings.medium_reading_list_state)
    previous = load_known_urls(state_path)
    new_urls = all_urls - previous

    print(f"\nPrevious state: {len(previous)} URLs")
    print(f"Current total:  {len(all_urls)} URLs")
    print(f"New articles:   {len(new_urls)}")

    if new_urls:
        print("\nNew URLs:")
        for url in sorted(new_urls):
            print(f"  {url}")

        if args.register:
            engine = create_engine(settings.database_url)
            session_factory = create_session_factory(engine)
            try:
                async with session_factory() as session:
                    registered, skipped = await register_new_urls(session, new_urls)
                print(f"\nRegistered {registered} articles, {skipped} non-medium skipped")
            finally:
                await engine.dispose()

    save_known_urls(state_path, frozenset(all_urls))
    print(f"\nState file updated: {state_path}")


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

    # reading-list
    rl_parser = subparsers.add_parser(
        "reading-list",
        help="Scrape Medium reading list for new articles",
    )
    rl_parser.add_argument(
        "--scroll-limit",
        type=int,
        default=100,
        help="Max scroll iterations (default 100)",
    )

    # bootstrap-state
    bs_parser = subparsers.add_parser(
        "bootstrap-state",
        help="Build state file from bookmark exports, report delta",
    )
    bs_parser.add_argument(
        "--extra-html",
        nargs="*",
        default=[],
        help="Additional HTML files to include (e.g. saved reading list page)",
    )
    bs_parser.add_argument(
        "--register",
        action="store_true",
        help="Register new URLs in the database for download",
    )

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
        "reading-list": cmd_reading_list,
        "bootstrap-state": cmd_bootstrap_state,
        "generate": cmd_generate,
        "push": cmd_push,
        "status": cmd_status,
    }

    asyncio.run(commands[args.command](settings, args))


if __name__ == "__main__":
    main()
