"""Celery tasks for article ingestion pipeline.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    name="aios.worker.tasks.articles.summarize_pending",
    bind=True,
    max_retries=1,
)
def summarize_pending(self: object) -> dict[str, object]:
    """Summarize articles that have been downloaded but not yet summarized.

    Runs via Celery Beat every 30 minutes. Uses Ollama with no Claude
    fallback to avoid unexpected API costs.

    Author: Leif Naess
    """
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.models.article import SummarizeStatus
    from aios.services.article_repository import (
        get_pending_summarization,
        update_summarization_result,
    )
    from aios.services.article_summarizer import (
        SummarizationResult,
        batch_summarize,
    )
    from aios.services.model_router import ModelRouter
    from aios.services.ollama import OllamaError

    settings = Settings()  # type: ignore[call-arg]

    async def _run() -> dict[str, object]:
        # Built inside the loop so their HTTP clients can be closed on it.
        engine = create_engine(settings.database_url)
        session_factory = create_session_factory(engine)
        try:
            async with ModelRouter.from_settings(settings) as router:
                return await _summarize(session_factory, router)
        finally:
            await engine.dispose()

    async def _summarize(
        session_factory: async_sessionmaker[AsyncSession], router: ModelRouter
    ) -> dict[str, object]:
        total_success = 0
        total_fail = 0

        async with session_factory() as session:
            articles = await get_pending_summarization(session, limit=100)

        if not articles:
            return {"success": True, "summarized": 0, "failed": 0}

        threshold = settings.summary_expanded_word_threshold
        batch = [(a.id, a.title, a.raw_markdown or "", a.word_count > threshold) for a in articles]
        expanded_model = settings.model_route_summarize

        async def on_result(article_id: int, result: SummarizationResult) -> None:
            async with session_factory() as sess:
                status = SummarizeStatus.COMPLETED if result.success else SummarizeStatus.FAILED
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
            total_success, total_fail = await batch_summarize(router, batch, on_result=on_result)
        except OllamaError:
            logger.error("Ollama unavailable during scheduled summarization")
            return {
                "success": False,
                "error": "Ollama unavailable",
                "summarized": total_success,
                "failed": total_fail,
            }

        return {
            "success": True,
            "summarized": total_success,
            "failed": total_fail,
        }

    return asyncio.run(_run())


@shared_task(
    name="aios.worker.tasks.articles.sync_hub",
    bind=True,
    max_retries=1,
)
def sync_hub(self: object) -> dict[str, object]:
    """Generate summary cards and push newly summarized articles to the hub.

    Runs via Celery Beat every hour.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.article_publisher import ArticlePublisher
    from aios.services.article_repository import (
        build_index_articles,
        get_pending_sync,
        mark_synced,
    )

    settings = Settings()  # type: ignore[call-arg]

    if not settings.context_hub_repo_url:
        return {"success": False, "error": "CONTEXT_HUB_REPO_URL not set"}

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    publisher = ArticlePublisher(
        repo_url=settings.context_hub_repo_url,
        clone_path=settings.context_hub_etl_clone_path,
    )

    async def _run() -> dict[str, object]:
        async with session_factory() as session:
            articles = await get_pending_sync(session, limit=500)

            if not articles:
                return {"success": True, "synced": 0}

            # Indexes are rewritten wholesale -- hand over each touched area's
            # full membership, not just this batch.
            index_articles = await build_index_articles(session, articles)

        results = publisher.publish_articles(articles, index_articles)

        async with session_factory() as session:
            for article_id, hub_path in results:
                await mark_synced(session, article_id, hub_path)
            await session.commit()

        publisher.commit_and_push(f"Sync {len(results)} article summary cards")

        await engine.dispose()
        return {"success": True, "synced": len(results)}

    return asyncio.run(_run())


@shared_task(
    name="aios.worker.tasks.articles.scrape_reading_list",
    bind=True,
    max_retries=1,
)
def scrape_reading_list(self: object) -> dict[str, object]:
    """Scrape Medium reading list and register new articles.

    Uses binary state file for delta detection.  Runs via Celery Beat
    on a configurable schedule (default 24 hours).

    Author: Leif Naess
    """
    from pathlib import Path

    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.article_scraper import (
        build_medium_cookies,
        load_known_urls,
        register_new_urls,
        save_known_urls,
        scrape_reading_list_urls,
    )

    settings = Settings()  # type: ignore[call-arg]

    if not settings.medium_sid:
        return {"success": False, "error": "MEDIUM_SID not set"}

    state_path = Path(settings.medium_reading_list_state)
    previous = load_known_urls(state_path)

    cookies = build_medium_cookies(
        sid=settings.medium_sid,
        uid=settings.medium_uid,
        cf_clearance=settings.medium_cf_clearance,
        cfuvid=settings.medium_cfuvid,
    )

    async def _run() -> dict[str, object]:
        current = await scrape_reading_list_urls(cookies, scroll_limit=100)

        if not current:
            return {"success": False, "error": "No URLs extracted from reading list"}

        new_urls = current - previous

        if not new_urls:
            save_known_urls(state_path, frozenset(current))
            return {"success": True, "total": len(current), "new": 0, "registered": 0}

        engine = create_engine(settings.database_url)
        session_factory = create_session_factory(engine)

        try:
            async with session_factory() as session:
                registered, skipped = await register_new_urls(session, new_urls)
        finally:
            await engine.dispose()

        save_known_urls(state_path, frozenset(current))
        return {
            "success": True,
            "total": len(current),
            "new": len(new_urls),
            "registered": registered,
            "skipped_non_medium": skipped,
        }

    return asyncio.run(_run())


@shared_task(
    name="aios.worker.tasks.articles.download_pending",
    bind=True,
    max_retries=1,
)
def download_pending(self: object) -> dict[str, object]:
    """Download articles with pending status.

    Runs via Celery Beat every hour. Uses Medium cookies from settings.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.article_scraper import (
        build_medium_cookies,
        download_pending_articles,
    )

    settings = Settings()  # type: ignore[call-arg]

    if not settings.medium_sid:
        return {"success": False, "error": "MEDIUM_SID not set"}

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    cookies = build_medium_cookies(
        sid=settings.medium_sid,
        uid=settings.medium_uid,
        cf_clearance=settings.medium_cf_clearance,
        cfuvid=settings.medium_cfuvid,
    )

    async def _run() -> dict[str, object]:
        async with session_factory() as session:
            downloaded, failed, paywalled = await download_pending_articles(
                session,
                cookies=cookies,
                limit=50,
            )

        await engine.dispose()
        return {
            "success": True,
            "downloaded": downloaded,
            "failed": failed,
            "paywalled": paywalled,
        }

    return asyncio.run(_run())
