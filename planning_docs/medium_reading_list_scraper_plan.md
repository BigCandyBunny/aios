# Medium Reading List — Incremental Ingestion Plan

**Goal:** Detect new articles in the Medium reading list using a binary
set-difference approach.  The primary data source is Medium's "Download
your information" export (Settings > Security), which produces numbered
bookmark HTML files.  A live page scraper supplements between exports.

**Author:** Leif Naess
**Status:** Implemented 2026-04-17

---

## Architecture

```
Medium "Download your information" export
  (bookmarks-0001.html … bookmarks-NNNN.html)
        │
        ▼
  Extract all article URLs from bookmark HTML files
        │
        ▼  (optional)
  Merge URLs from saved reading list HTML pages (--extra-html)
        │
        ▼
  Load previous URL set from binary state file (pickle frozenset)
        │
        ▼
  Compute delta: new_urls = current_set - previous_set
        │
        ▼
  Report new URLs; optionally register in database (--register)
        │
        ▼
  Overwrite binary state file with current_set (atomic write)
        │
        ▼
  Existing pipeline takes over: download → summarize → generate → push
```

### Supplementary: Live page scraper

```
Medium reading list page (https://medium.com/me/list/reading-list)
        │
        ▼
  Crawl4AI (headless, Medium cookies, JS infinite scroll)
        │
        ▼
  Extract article URLs by regex pattern
        │
        ▼
  Same delta detection + registration as above
```

---

## Data Sources

### Primary: Medium "Download your information"

Medium's account settings (Settings > Security > Download your
information) exports the complete reading list as paginated HTML files.
This is the authoritative source — it contains every article regardless
of browser scroll position.

- **Location:** `data/bookmarks/` (configurable via `MEDIUM_BOOKMARKS_DIR`)
- **File pattern:** `bookmarks-*.html`
- **Current baseline:** 47 files, 4,228 unique URLs (as of 2026-04-17)

### Secondary: Saved reading list HTML page

A browser "Save as" of `https://medium.com/me/list/reading-list` captures
only articles visible at save time (Medium uses infinite scroll).  Useful
for quick delta checks between full exports.

### Tertiary: Live page scraper (Crawl4AI)

The `reading-list` CLI command scrapes the live page with authenticated
cookies and auto-scrolls via JavaScript.  Requires valid `MEDIUM_SID`
cookie.

---

## Binary State File

**Path:** `data/medium_reading_list.bin` (configurable via
`MEDIUM_READING_LIST_STATE`)

**Format:** Pickled `frozenset[str]` of normalized URLs.

**Atomic writes:** Written to `.tmp` first, then `os.replace()` to avoid
corruption on crash.  `load_known_urls()` catches `UnpicklingError` and
starts fresh if the file is corrupt.

**Current state:** 4,249 URLs (4,228 from exports + 21 from saved HTML).

---

## URL Pattern Matching

Medium article URLs embed a hex article ID at the end of the slug,
separated by a hyphen:

```
https://medium.com/@user/slug-title-words-ca44430f4df6
https://medium.com/p/slug-title-b8ea21bc9a00
https://towardsdatascience.com/article-title-abcdef1234567890
```

The regex (`MEDIUM_ARTICLE_URL_RE`) matches:
- `medium.com` articles: `/.+-[a-f0-9]{8,}` or `/p/.+`
- Subdomain publications: `towardsdatascience`, `betterprogramming`,
  `levelup` with `/.+-[a-f0-9]{8,}`

Non-article links (profiles, tags, navigation) are filtered out.

**Caveat:** A naive regex like `/[a-f0-9]{8,}` (expecting a pure hex
path segment) fails because the hex ID is embedded in the slug after a
hyphen, not a standalone path component.  See
`memory/project_medium_url_regex.md`.

---

## CLI Commands

### `bootstrap-state` (primary workflow)

```bash
# Report delta only (dry run)
uv run python scripts/ingest_medium.py bootstrap-state

# Include extra HTML files
uv run python scripts/ingest_medium.py bootstrap-state \
  --extra-html "data/List_ Reading list _ Curated by Leif Naess _ Medium.html"

# Report delta AND register new URLs for download
uv run python scripts/ingest_medium.py bootstrap-state --register
```

**Output:**
```
Bookmark files: 47 -> 4228 unique URLs
Extra HTML ...: 21 URLs, 21 new

Previous state: 4249 URLs
Current total:  4618 URLs
New articles:   369

New URLs:
  https://medium.com/@alice/new-article-abc12345
  ...

State file updated: data/medium_reading_list.bin
```

### `reading-list` (supplementary — live scrape)

```bash
uv run python scripts/ingest_medium.py reading-list [--scroll-limit 100]
```

Requires `MEDIUM_SID` cookie.  Scrapes the live page, diffs against state
file, registers new URLs, updates state.

### Existing commands (unchanged)

```bash
uv run python scripts/ingest_medium.py download [--limit N] [--retry-failed]
uv run python scripts/ingest_medium.py summarize [--limit N] [--batch-size 50]
uv run python scripts/ingest_medium.py recategorize [--limit N] [--batch-size 200]
uv run python scripts/ingest_medium.py generate [--limit N]
uv run python scripts/ingest_medium.py push
uv run python scripts/ingest_medium.py status
```

---

## Celery Beat Schedule

The live page scraper runs on a configurable schedule (default 24 hours):

```python
"articles-scrape-reading-list": {
    "task": "aios.worker.tasks.articles.scrape_reading_list",
    "schedule": float(_env_int("SCHEDULE_ARTICLES_READING_LIST", 86400)),
}
```

Configure via `SCHEDULE_ARTICLES_READING_LIST` env var (seconds).

---

## Typical Workflow

1. **Periodically:** Request "Download your information" from Medium
   settings — place new bookmark files in `data/bookmarks/`
2. **Run:** `bootstrap-state` to see new articles since last export
3. **Run:** `bootstrap-state --register` to queue them for the pipeline
4. **Automated:** Beat schedule runs `download` (hourly) →
   `summarize` (30 min) → `sync_hub` (hourly)
5. **Between exports:** `reading-list` command or Beat task catches
   newly added articles via live scrape

---

## Files Changed

| File | Change |
|------|--------|
| `src/aios/services/article_scraper.py` | `load_known_urls()`, `save_known_urls()`, `extract_reading_list_urls()`, `scrape_reading_list_urls()`, `register_new_urls()`, `MEDIUM_ARTICLE_URL_RE` |
| `src/aios/config.py` | `medium_reading_list_state`, `schedule_articles_reading_list`, updated `medium_bookmarks_dir` default |
| `scripts/ingest_medium.py` | `reading-list` and `bootstrap-state` subcommands, updated module docstring |
| `src/aios/worker/tasks/articles.py` | `scrape_reading_list` Celery task |
| `src/aios/worker/beat_schedule.py` | `articles-scrape-reading-list` entry |
| `tests/test_article_reading_list.py` | 20 tests: load/save, delta, URL extraction, full flow |

---

## Tests

20 unit tests in `tests/test_article_reading_list.py`:

| Class | Tests | Coverage |
|-------|-------|----------|
| `TestLoadKnownUrls` | 5 | Missing file, existing frozenset, set→frozenset, corrupt, wrong type |
| `TestSaveKnownUrls` | 4 | Parent dirs, round trip, no tmp left, overwrite |
| `TestDeltaComputation` | 4 | New detected, identical=empty, first run, removed ignored |
| `TestExtractReadingListUrls` | 6 | Medium URLs, subdomain pubs, non-article filtered, normalized, deduped, empty |
| `TestFullDeltaFlow` | 1 | Two-run simulation with state persistence |

---

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Medium export format changes | URL extraction uses BeautifulSoup `<a href>` parsing — resilient to layout changes |
| Regex misses new Medium subdomain publications | Pattern is extensible; real URL samples validated from bookmark files |
| Pickle file corruption | Atomic write (tmp + `os.replace`); load catches errors and starts fresh |
| Cookie expiry breaks live scraper | Live scraper is supplementary; primary workflow uses export files (no cookies needed) |
| Large delta on first run | `--register` flag is opt-in; dry run by default |
