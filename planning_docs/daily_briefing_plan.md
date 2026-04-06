# Daily Briefing Feature (Revised)

Revised 2026-04-06 after plan-challenger critique. See `critique_daily_briefing.md`.

## Context

AIOS has 8,682 articles, Gmail summaries, and agent chat — but no proactive daily summary. A daily briefing at 07:00 makes AIOS useful before the user opens it.

## Approach

Template-based (no LLM) Celery Beat task at 07:00 UTC. Queries PostgreSQL for last-24h activity, formats a Markdown message, stores in a `briefings` table, sends to all configured Telegram users. Each data source is independently fault-tolerant — a failure in one section degrades gracefully without killing the whole briefing.

## Critique Fixes Applied

| Critique | Fix |
|----------|-----|
| No `UNIQUE` on `period_start` — duplicates on Beat restart | `UNIQUE` constraint + idempotency check before insert |
| `body_text` stored before Telegram 4096 truncation | Enforce limit in `format_briefing_message` before storage |
| `engine.dispose()` missing | Include in task `_run()`, matching articles.py |
| `ProcessedEmail` uses `processed_at` not `created_at` | Query by `processed_at` |
| Event `source` values are unverified assumptions | Query actual `DISTINCT source`, no assumed labels |
| Email subjects not sanitized for Telegram Markdown | Escape `*`, `_`, `` ` ``, `[` before interpolation |
| Empty `allowed_user_ids` silently sends nothing | Log warning |
| No guard on empty `telegram_bot_token` | Check before dispatching |
| Session pattern mismatch | `generate_briefing` takes session (injected by task) |
| Period window drift from execution time | Anchor to 07:00 UTC boundaries |
| List endpoint returns full `body_text` | List = metadata only; detail = full body |
| Missing 404 on detail endpoint | `scalar_one_or_none()` + explicit 404 |
| `max_retries` unspecified | `max_retries=2, retry_backoff=True` |

---

## Files to Create

### 1. `src/aios/models/briefing.py` — Briefing ORM model

Columns: `id`, `articles_ingested`, `articles_summarized`, `articles_synced`, `articles_failed`, `emails_processed`, `messages_count`, `events_count`, `body_text` (Text, pre-truncated to 4096), `period_start` (DateTime, **unique**), `period_end` (DateTime), `created_at` (server default).

Register in `src/aios/models/__init__.py`.

### 2. `alembic/versions/c6d3e4f5a7b8_add_briefings_table.py` — Migration

- `down_revision = "b5e2f3a4d6c7"`
- Index on `created_at` for dashboard queries
- `UNIQUE` constraint on `period_start`

### 3. `src/aios/services/briefing.py` — Core logic

**Data classes:**

```python
@dataclass
class ArticleStats:
    ingested: int
    summarized: int
    synced: int
    failed: int

@dataclass
class EmailStats:
    count: int
    subjects: list[str]  # max 5, sanitized for Telegram Markdown
```

**Data gathering (each in try/except, returns defaults on failure):**

- `get_recent_article_stats(session, since)` → ArticleStats
  - Queries `Article` by `created_at`, `summarized_at`, `synced_at` >= since
  - Failed: `download_status == FAILED or summarize_status == FAILED` (all-time health)
- `get_recent_email_activity(session, since)` → EmailStats
  - Queries `ProcessedEmail` by **`processed_at`** >= since (correct column name)
  - 5 most recent subjects, escaped for Telegram Markdown
- `get_recent_chat_activity(session, since)` → int
  - Count `Message` where `role == "user"` and `created_at >= since
- `get_recent_event_counts(session, since)` → dict[str, int]
  - `GROUP BY source` where `created_at >= since — uses actual stored values

**Utility:**

- `escape_telegram_markdown(text)` → str — escapes `*`, `_`, `` ` ``, `[`

**Formatting:**

- `format_briefing_message(...)` → str
  - Enforces 4096-char limit **before return** (truncates subjects if needed)
  - "All quiet" when all counts are zero

**Orchestrator:**

- `generate_briefing(session)` → Briefing
  - **Anchored period**: `period_end = today 07:00 UTC`, `period_start = yesterday 07:00 UTC` (not `now()`)
  - Each data query in own try/except — failure shows "unavailable"
  - Returns Briefing instance (caller commits)

### 4. `src/aios/worker/tasks/briefing.py` — Celery task

```python
@shared_task(
    name="aios.worker.tasks.briefing.send_daily_briefing",
    bind=True,
    max_retries=2,
    retry_backoff=True,
)
def send_daily_briefing(self) -> dict[str, object]:
```

- Creates engine + session factory (articles.py pattern)
- **Idempotency**: query for existing Briefing with same `period_start`, skip if exists
- Calls `generate_briefing(session)`, commits
- **Guards**: check `telegram_bot_token` and `allowed_user_ids`, log warnings if empty
- Sends to ALL `settings.allowed_user_ids` via `send_telegram.delay()`
- `await engine.dispose()` at end

### 5. `src/aios/api/routes/briefings.py` — Dashboard API

- `GET /api/briefings?limit=7` — metadata only (id, counts, period, created_at). No `body_text`.
- `GET /api/briefings/{id}` — full detail with `body_text`. 404 via `scalar_one_or_none()`.
- Auth-protected by default (not in `PUBLIC_PATHS` or `PUBLIC_PREFIXES`).

### 6. `tests/test_briefing.py` (~15 tests)

- Model: create, unique constraint on `period_start`
- Article stats: recent vs old articles, empty DB
- Email activity: count by `processed_at`, 5-subject limit, Markdown escaping
- Chat activity: user role only, time window respected
- Event counts: grouped by actual source values
- Format: structure, under 4096 chars, all-zeros "All quiet", subject truncation
- `generate_briefing`: partial failure degrades, period anchoring correct
- Idempotency: second call with same period returns existing

---

## Files to Modify

- `src/aios/worker/beat_schedule.py` — add `crontab(hour=7, minute=0)` (first crontab usage, import `from celery.schedules import crontab`)
- `src/aios/worker/celery_app.py` — add `"aios.worker.tasks.briefing"` to `include`
- `src/aios/api/app.py` — register briefings router
- `src/aios/models/__init__.py` — register Briefing model

---

## Briefing Content (template, not LLM)

```
*AIOS Daily Briefing*
_2026-04-06 07:00 UTC_

*Articles*
  Ingested: 12 | Summarized: 8 | Synced: 5
  Pipeline: 0 failed

*Emails*
  Processed: 4
  - Re: Project update
  - Invoice from AWS
  - Newsletter: AI Weekly

*Chat Activity*
  3 user messages

*System Events*
  gmail: 4 | telegram: 8
```

---

## Verification

1. `uv run ruff format . && uv run ruff check . --fix`
2. `uv run pyright` — 0 errors on new files
3. `uv run pytest tests/test_briefing.py -v` — all pass
4. `alembic upgrade head` — migration applies
5. Manual trigger: call task directly, check Telegram receipt + DB record
6. `curl http://localhost:8000/api/briefings` — returns stored briefing
7. Re-trigger same task — idempotency guard prevents duplicate
