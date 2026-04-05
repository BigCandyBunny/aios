"""Download Medium bookmarks and convert to Markdown using Crawl4AI.

Reads article URLs from a bookmarks HTML export, authenticates with
Medium cookies (sid, uid, cf_clearance) via headless browser, and
writes clean Markdown files to an output directory.

Usage:
    uv run python scripts/medium_to_markdown.py [limit]

Author: Leif Naess
"""

import asyncio
import logging
import os
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


def extract_urls_from_bookmarks(bookmarks_path: Path, limit: int = 0) -> list[str]:
    """Extract href URLs from a Medium bookmarks HTML export.

    Author: Leif Naess

    Args:
        bookmarks_path: Path to the bookmarks HTML file.
        limit: Maximum number of URLs to return. 0 means all.

    Returns:
        List of URL strings.
    """
    html = bookmarks_path.read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    urls: list[str] = []
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        if isinstance(href, str) and "medium.com" in href:
            urls.append(href)
    if limit > 0:
        return urls[:limit]
    return urls


def slugify(text: str) -> str:
    """Convert a title string to a filesystem-safe kebab-case slug.

    Author: Leif Naess

    Args:
        text: The title text to slugify.

    Returns:
        A kebab-case string safe for filenames.
    """
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text[:80].strip("-")


def is_paywalled(markdown: str) -> bool:
    """Check if the markdown content contains Medium paywall markers.

    Author: Leif Naess

    Args:
        markdown: The converted markdown text.

    Returns:
        True if paywall markers are detected.
    """
    markers = [
        "Create an account to read the full story",
        "The author made this story available to Medium members only",
    ]
    return any(marker in markdown for marker in markers)


def _load_medium_cookies() -> list[dict[str, str | bool]]:
    """Load Medium cookies from environment variables.

    Author: Leif Naess

    Returns:
        List of cookie dicts for Crawl4AI BrowserConfig.

    Raises:
        SystemExit: If required MEDIUM_SID is not set.
    """
    sid = os.environ.get("MEDIUM_SID")
    if not sid:
        print("Error: MEDIUM_SID not set in .env")
        sys.exit(1)

    uid = os.environ.get("MEDIUM_UID", "")
    cf_clearance = os.environ.get("MEDIUM_CF_CLEARANCE", "")
    cfuvid = os.environ.get("MEDIUM_CFUVID", "")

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

    if uid:
        cookies.append(
            {
                "name": "uid",
                "value": uid,
                "domain": ".medium.com",
                "path": "/",
                "secure": True,
                "httpOnly": True,
                "sameSite": "None",
            }
        )

    if cf_clearance:
        cookies.append(
            {
                "name": "cf_clearance",
                "value": cf_clearance,
                "domain": ".medium.com",
                "path": "/",
                "secure": True,
                "httpOnly": True,
                "sameSite": "None",
            }
        )

    if cfuvid:
        cookies.append(
            {
                "name": "_cfuvid",
                "value": cfuvid,
                "domain": ".medium.com",
                "path": "/",
                "secure": True,
                "httpOnly": True,
                "sameSite": "None",
            }
        )

    return cookies


async def download_articles(
    urls: list[str], cookies: list[dict[str, str | bool]], output_dir: Path
) -> tuple[int, int]:
    """Download Medium articles and save as Markdown.

    Author: Leif Naess

    Args:
        urls: List of Medium article URLs.
        cookies: List of cookie dicts for browser config.
        output_dir: Directory to write .md files into.

    Returns:
        Tuple of (successes, failures).
    """
    browser_config = BrowserConfig(
        headless=True,
        cookies=cookies,
        extra_args=["--disable-blink-features=AutomationControlled"],
    )

    run_config = CrawlerRunConfig(
        wait_until="networkidle",
        page_timeout=45000,
        word_count_threshold=10,
        exclude_external_links=True,
        remove_overlay_elements=True,
    )

    successes = 0
    failures = 0

    async with AsyncWebCrawler(config=browser_config) as crawler:
        for i, url in enumerate(urls, start=1):
            try:
                print(f"[{i}/{len(urls)}] Downloading: {url}")
                result = await crawler.arun(url=url, config=run_config)

                if not result.success:
                    print(f"  Failed: {result.error_message}")
                    failures += 1
                    continue

                title = result.metadata.get("title", "") if result.metadata else ""
                if not title:
                    title = f"untitled-{i}"

                slug = slugify(title)
                if not slug:
                    slug = f"article-{i}"

                header = f'---\ntitle: "{title}"\nsource: {url}\n---\n\n'
                markdown = header + (result.markdown or "").strip() + "\n"

                if is_paywalled(markdown):
                    print(f"  Warning: PAYWALLED — {title}")

                filepath = output_dir / f"{slug}.md"
                filepath.write_text(markdown, encoding="utf-8")
                print(f"  Saved: {filepath.name} ({len(markdown)} chars)")
                successes += 1

            except Exception:
                logger.exception("Error downloading article %d: %s", i, url)
                failures += 1

            if i < len(urls):
                await asyncio.sleep(2)

    return successes, failures


def main() -> None:
    """Download Medium bookmarks and convert to Markdown.

    Author: Leif Naess
    """
    load_dotenv()

    cookies = _load_medium_cookies()
    print(f"Loaded {len(cookies)} Medium cookies")

    bookmarks_path = Path("data/context-hub/medium-bookmarks-0001.html")
    output_dir = Path("data/context-hub/medium-articles")
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10

    if not bookmarks_path.exists():
        print(f"Error: bookmarks file not found: {bookmarks_path}")
        sys.exit(1)

    output_dir.mkdir(parents=True, exist_ok=True)

    urls = extract_urls_from_bookmarks(bookmarks_path, limit=limit)
    print(f"Found {len(urls)} URLs to process\n")

    successes, failures = asyncio.run(download_articles(urls, cookies, output_dir))
    print(f"\nDone: {successes} saved, {failures} failed out of {len(urls)} total")


if __name__ == "__main__":
    main()
