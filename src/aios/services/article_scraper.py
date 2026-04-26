"""Article scraper service — download Medium articles via Crawl4AI.

Processes bookmark HTML exports, deduplicates by URL hash, downloads
articles with cookie authentication, and stores results in PostgreSQL.
Supports scraping the Medium reading list page with binary set-diff
for incremental ingestion.

Author: Leif Naess
"""

import asyncio
import logging
import os
import pickle
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.article import ArticleSource, DownloadStatus
from aios.services.article_repository import (
    compute_url_hash,
    get_by_url_hash,
    update_download_result,
    upsert_from_bookmark,
)

logger = logging.getLogger(__name__)

PAYWALL_MARKERS = [
    "Create an account to read the full story",
    "The author made this story available to Medium members only",
]

CONSECUTIVE_PAYWALL_THRESHOLD = 3


def normalize_url(url: str) -> str:
    """Normalize a URL for consistent deduplication.

    Strips query parameters, fragments, lowercases hostname,
    and preserves path case (case-sensitive on Medium).

    Author: Leif Naess

    Args:
        url: Raw URL string.

    Returns:
        Normalized URL string.
    """
    parsed = urlparse(url)
    normalized = urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/"),
            "",  # params
            "",  # query stripped
            "",  # fragment stripped
        )
    )
    return normalized


def is_medium_domain(url: str) -> bool:
    """Check if a URL is on a medium.com domain.

    Non-medium.com domains (towardsdatascience.com, betterprogramming.pub)
    need different cookie handling.

    Author: Leif Naess

    Args:
        url: URL string to check.

    Returns:
        True if the URL hostname contains medium.com.
    """
    hostname = urlparse(url).netloc.lower()
    return "medium.com" in hostname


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


def check_paywalled(markdown: str) -> bool:
    """Check if markdown content contains Medium paywall markers.

    Author: Leif Naess

    Args:
        markdown: The converted markdown text.

    Returns:
        True if paywall markers are detected.
    """
    return any(marker in markdown for marker in PAYWALL_MARKERS)


def extract_urls_from_bookmarks(bookmarks_path: Path) -> list[str]:
    """Extract all href URLs from a Medium bookmarks HTML export.

    Author: Leif Naess

    Args:
        bookmarks_path: Path to the bookmarks HTML file.

    Returns:
        List of URL strings.
    """
    html = bookmarks_path.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    urls: list[str] = []
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        if isinstance(href, str) and href.startswith("http"):
            urls.append(href)
    return urls


def build_medium_cookies(
    sid: str,
    uid: str = "",
    cf_clearance: str = "",
    cfuvid: str = "",
) -> list[dict[str, str | bool]]:
    """Build Crawl4AI cookie list from Medium credentials.

    Author: Leif Naess

    Args:
        sid: Medium session cookie.
        uid: Medium user ID cookie.
        cf_clearance: Cloudflare clearance cookie.
        cfuvid: Cloudflare unique visitor ID cookie.

    Returns:
        List of cookie dicts for BrowserConfig.
    """
    cookies: list[dict[str, str | bool]] = [
        {
            "name": "sid",
            "value": sid,
            "domain": ".medium.com",
            "path": "/",
            "secure": True,
            "httpOnly": True,
            "sameSite": "None",
        },
    ]

    optional = [
        ("uid", uid),
        ("cf_clearance", cf_clearance),
        ("_cfuvid", cfuvid),
    ]
    for name, value in optional:
        if value:
            cookies.append(
                {
                    "name": name,
                    "value": value,
                    "domain": ".medium.com",
                    "path": "/",
                    "secure": True,
                    "httpOnly": True,
                    "sameSite": "None",
                }
            )

    return cookies


async def ingest_bookmark_files(
    session: AsyncSession,
    bookmarks_dir: Path,
) -> tuple[int, int, int]:
    """Parse all bookmark HTML files and register URLs in the database.

    Does not download — only creates article rows with pending status.
    Non-medium.com URLs are marked as skipped.

    Author: Leif Naess

    Args:
        session: Async database session.
        bookmarks_dir: Directory containing bookmarks-*.html files.

    Returns:
        Tuple of (registered, skipped_duplicate, skipped_non_medium).
    """
    bookmark_files = sorted(bookmarks_dir.glob("bookmarks-*.html"))
    if not bookmark_files:
        logger.warning("No bookmark files found in %s", bookmarks_dir)
        return 0, 0, 0

    registered = 0
    skipped_duplicate = 0
    skipped_non_medium = 0

    for bf in bookmark_files:
        urls = extract_urls_from_bookmarks(bf)
        for url in urls:
            normalized = normalize_url(url)
            url_hash = compute_url_hash(normalized)

            existing = await get_by_url_hash(session, url_hash)
            if existing:
                skipped_duplicate += 1
                continue

            if not is_medium_domain(url):
                await upsert_from_bookmark(
                    session,
                    source_url=normalized,
                    url_hash=url_hash,
                    source_file=bf.name,
                    source=ArticleSource.MEDIUM,
                )
                # Mark as skipped — needs different auth handling
                from aios.models.article import Article

                article = await get_by_url_hash(session, url_hash)
                if article:
                    from sqlalchemy import update

                    stmt = (
                        update(Article)
                        .where(Article.id == article.id)
                        .values(
                            download_status=DownloadStatus.SKIPPED,
                            error_message="Non-medium.com domain; needs separate auth",
                        )
                    )
                    await session.execute(stmt)
                skipped_non_medium += 1
                continue

            await upsert_from_bookmark(
                session,
                source_url=normalized,
                url_hash=url_hash,
                source_file=bf.name,
                source=ArticleSource.MEDIUM,
            )
            registered += 1

    await session.commit()
    return registered, skipped_duplicate, skipped_non_medium


async def download_pending_articles(
    session: AsyncSession,
    cookies: list[dict[str, str | bool]],
    limit: int = 0,
    retry_failed: bool = False,
) -> tuple[int, int, int]:
    """Download articles with pending (or failed) status from the database.

    Author: Leif Naess

    Args:
        session: Async database session.
        cookies: Medium cookies for Crawl4AI.
        limit: Max articles to download. 0 means all pending.
        retry_failed: If True, also retry failed downloads.

    Returns:
        Tuple of (downloaded, failed, paywalled).
    """
    from aios.services.article_repository import (
        get_failed_downloads,
        get_pending_downloads,
    )

    batch_limit = limit if limit > 0 else 10000
    articles = await get_pending_downloads(session, limit=batch_limit)
    if retry_failed:
        failed = await get_failed_downloads(session, limit=batch_limit - len(articles))
        articles.extend(failed)

    if not articles:
        logger.info("No articles to download")
        return 0, 0, 0

    browser_config = BrowserConfig(
        headless=True,
        cookies=cookies,
        extra_args=["--disable-blink-features=AutomationControlled"],
    )

    run_config = CrawlerRunConfig(
        # Medium pages rarely reach networkidle (telemetry/ads keep the
        # network busy past 45s), so wait for DOM parse instead.
        wait_until="domcontentloaded",
        page_timeout=60000,
        word_count_threshold=10,
        exclude_external_links=True,
        remove_overlay_elements=True,
    )

    downloaded = 0
    failed = 0
    paywalled = 0
    consecutive_paywalled = 0
    backoff_seconds = 2.0

    async with AsyncWebCrawler(config=browser_config) as crawler:
        for i, article in enumerate(articles, start=1):
            try:
                print(f"[{i}/{len(articles)}] Downloading: {article.source_url}")
                result: Any = await crawler.arun(url=article.source_url, config=run_config)

                if not result.success:
                    logger.error(
                        "Crawl failed for %s: %s",
                        article.source_url,
                        result.error_message,
                    )
                    await update_download_result(
                        session,
                        article.id,
                        raw_markdown="",
                        title=article.title,
                        slug=article.slug,
                        word_count=0,
                        is_paywalled=False,
                        download_status=DownloadStatus.FAILED,
                        error_message=result.error_message or "Crawl failed",
                    )
                    await session.commit()
                    failed += 1
                    backoff_seconds = min(backoff_seconds * 2, 30.0)
                    await asyncio.sleep(backoff_seconds)
                    continue

                title = result.metadata.get("title", "") if result.metadata else ""
                if not title:
                    title = f"untitled-{article.id}"

                markdown = (result.markdown or "").strip()
                is_pw = check_paywalled(markdown)

                slug = slugify(title)
                if not slug:
                    slug = f"article-{article.id}"

                word_count = len(markdown.split())

                if is_pw:
                    consecutive_paywalled += 1
                    paywalled += 1
                    status = DownloadStatus.PAYWALLED
                    print(f"  PAYWALLED: {title}")

                    if consecutive_paywalled >= CONSECUTIVE_PAYWALL_THRESHOLD:
                        logger.warning(
                            "%d consecutive paywalled articles detected. "
                            "cf_clearance cookie likely expired. Halting.",
                            consecutive_paywalled,
                        )
                        await update_download_result(
                            session,
                            article.id,
                            raw_markdown=markdown,
                            title=title,
                            slug=slug,
                            word_count=word_count,
                            is_paywalled=True,
                            download_status=status,
                        )
                        await session.commit()
                        print(
                            f"\nHalted: {consecutive_paywalled} consecutive paywalled "
                            f"articles. Refresh cf_clearance cookie in .env and re-run."
                        )
                        return downloaded, failed, paywalled
                else:
                    consecutive_paywalled = 0
                    status = DownloadStatus.COMPLETED
                    downloaded += 1
                    print(f"  OK: {title} ({word_count} words)")

                await update_download_result(
                    session,
                    article.id,
                    raw_markdown=markdown,
                    title=title,
                    slug=slug,
                    word_count=word_count,
                    is_paywalled=is_pw,
                    download_status=status,
                )
                await session.commit()

                # Reset backoff on success
                backoff_seconds = 2.0

            except Exception:
                logger.exception(
                    "Error downloading article %d: %s", article.id, article.source_url
                )
                await update_download_result(
                    session,
                    article.id,
                    raw_markdown="",
                    title=article.title,
                    slug=article.slug,
                    word_count=0,
                    is_paywalled=False,
                    download_status=DownloadStatus.FAILED,
                    error_message="Unexpected error during download",
                )
                await session.commit()
                failed += 1

            # Polite delay between requests
            if i < len(articles):
                await asyncio.sleep(backoff_seconds)

    return downloaded, failed, paywalled


# ---------------------------------------------------------------------------
# Binary state persistence for reading list delta detection
# ---------------------------------------------------------------------------

MEDIUM_ARTICLE_URL_RE = re.compile(
    r"https?://(?:[\w-]+\.)?medium\.com/.+-[a-f0-9]{8,}"
    r"|https?://(?:[\w-]+\.)?medium\.com/p/.+"
    r"|https?://(?:towardsdatascience|betterprogramming|levelup)"
    r"\.(?:com|pub)/.+-[a-f0-9]{8,}"
)


def load_known_urls(state_path: Path) -> frozenset[str]:
    """Load previously seen URLs from a binary pickle file.

    Returns an empty frozenset when the file does not exist (first run)
    or is corrupt.

    Author: Leif Naess

    Args:
        state_path: Path to the binary state file.

    Returns:
        Frozen set of normalized URL strings.
    """
    if not state_path.exists():
        return frozenset()
    try:
        data = state_path.read_bytes()
        result = pickle.loads(data)  # noqa: S301 — trusted self-generated file
        if isinstance(result, (set, frozenset)):
            return frozenset(result)
        logger.warning("State file contained unexpected type %s, starting fresh", type(result))
        return frozenset()
    except (pickle.UnpicklingError, EOFError, ValueError):
        logger.exception("Corrupt state file %s, starting fresh", state_path)
        return frozenset()


def save_known_urls(state_path: Path, urls: frozenset[str]) -> None:
    """Atomically write the URL set to a binary pickle file.

    Writes to a temporary file first, then replaces the target to
    avoid corruption on crash.

    Author: Leif Naess

    Args:
        state_path: Path to the binary state file.
        urls: Frozen set of normalized URL strings to persist.
    """
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = state_path.with_suffix(".tmp")
    tmp_path.write_bytes(pickle.dumps(urls))
    os.replace(tmp_path, state_path)


def extract_reading_list_urls(html: str) -> set[str]:
    """Extract and normalize Medium article URLs from reading list HTML.

    Parses all anchor hrefs and filters by Medium article URL patterns.

    Author: Leif Naess

    Args:
        html: Raw HTML string from the reading list page.

    Returns:
        Set of normalized URL strings.
    """
    soup = BeautifulSoup(html, "html.parser")
    urls: set[str] = set()
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        if not isinstance(href, str) or not href.startswith("http"):
            continue
        normalized = normalize_url(href)
        if MEDIUM_ARTICLE_URL_RE.match(normalized):
            urls.add(normalized)
    return urls


_SCROLL_JS = """
(async () => {
    let prev = 0;
    let stable = 0;
    const limit = %d;
    for (let i = 0; i < limit; i++) {
        window.scrollTo(0, document.body.scrollHeight);
        await new Promise(r => setTimeout(r, 1500));
        const cur = document.body.scrollHeight;
        if (cur === prev) { stable++; } else { stable = 0; }
        if (stable >= 3) break;
        prev = cur;
    }
})();
"""


async def scrape_reading_list_urls(
    cookies: list[dict[str, str | bool]],
    scroll_limit: int = 100,
) -> set[str]:
    """Scrape the Medium reading list page and extract article URLs.

    Opens ``https://medium.com/me/list/reading-list`` with authenticated
    cookies, scrolls to load lazy-loaded entries, then extracts article
    URLs by href pattern.

    Author: Leif Naess

    Args:
        cookies: Medium cookies from ``build_medium_cookies()``.
        scroll_limit: Maximum scroll iterations (safety cap).

    Returns:
        Set of normalized article URL strings.
    """
    reading_list_url = "https://medium.com/me/list/reading-list"

    browser_config = BrowserConfig(
        headless=True,
        cookies=cookies,
        extra_args=["--disable-blink-features=AutomationControlled"],
    )

    run_config = CrawlerRunConfig(
        wait_until="networkidle",
        page_timeout=60000,
        js_code=_SCROLL_JS % scroll_limit,
    )

    async with AsyncWebCrawler(config=browser_config) as crawler:
        result: Any = await crawler.arun(url=reading_list_url, config=run_config)

    if not result.success:
        logger.error("Failed to load reading list: %s", result.error_message)
        return set()

    html = result.html or ""
    urls = extract_reading_list_urls(html)
    logger.info("Extracted %d article URLs from reading list page", len(urls))
    return urls


async def register_new_urls(
    session: AsyncSession,
    new_urls: set[str],
) -> tuple[int, int]:
    """Register new URLs in the database, skipping non-medium domains.

    Author: Leif Naess

    Args:
        session: Async database session.
        new_urls: Set of normalized URLs to register.

    Returns:
        Tuple of (registered, skipped_non_medium).
    """
    registered = 0
    skipped_non_medium = 0

    for url in sorted(new_urls):
        url_hash = compute_url_hash(url)

        existing = await get_by_url_hash(session, url_hash)
        if existing:
            continue

        if not is_medium_domain(url):
            await upsert_from_bookmark(
                session,
                source_url=url,
                url_hash=url_hash,
                source_file="reading-list-scrape",
                source=ArticleSource.MEDIUM,
            )
            from sqlalchemy import update

            from aios.models.article import Article

            article = await get_by_url_hash(session, url_hash)
            if article:
                stmt = (
                    update(Article)
                    .where(Article.id == article.id)
                    .values(
                        download_status=DownloadStatus.SKIPPED,
                        error_message="Non-medium.com domain; needs separate auth",
                    )
                )
                await session.execute(stmt)
            skipped_non_medium += 1
            continue

        await upsert_from_bookmark(
            session,
            source_url=url,
            url_hash=url_hash,
            source_file="reading-list-scrape",
            source=ArticleSource.MEDIUM,
        )
        registered += 1

    await session.commit()
    return registered, skipped_non_medium
