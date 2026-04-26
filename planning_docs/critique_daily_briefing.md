# Daily Briefing Plan — Critique

Plan reviewed: `planning_docs/daily_briefing_plan.md`
Date: 2026-04-06

---

## Highest-Risk Findings

| Risk | Severity | Location in Plan |
|---|---|---|
| No `UNIQUE` constraint on `period_start` — Beat restarts or duplicates create multiple briefings for same day | High | Briefing model definition |
| `body_text` stored before Telegram truncation at 4096 chars — DB and delivered message can differ | Medium | `generate_briefing` + `TelegramService` |
| `engine.dispose()` not mentioned — connection pool leak per task execution | Medium | Task file pattern |
| `ProcessedEmail` has `processed_at` not `created_at` — wrong column name in query | Medium | `get_recent_email_activity` |
| Event `source` values are free-form strings — `"gmail"`/`"telegram"` labels are unvalidated assumptions | Medium | `get_recent_event_counts` |
| Gmail email subjects interpolated into Telegram Markdown without sanitizing `*`, `_`, `` ` `` chars | Medium | `format_briefing_message` |
| Empty `allowed_user_ids` silently produces no deliveries with no log warning | Low | `send_daily_briefing` task |
| `crontab` import is a new pattern — no existing usage to reference | Low | `beat_schedule.py` |

---

## Incorrect Assumptions About Existing Code

### `ProcessedEmail.processed_at` not `created_at`
The plan's `get_recent_email_activity` will query by a `created_at` column that does not exist. The actual timestamp column on `ProcessedEmail` is `processed_at` (see `src/aios/models/email_tracker.py`).

### `crontab` is a new pattern
All existing entries in `src/aios/worker/beat_schedule.py` use float-second intervals. No `crontab` import exists anywhere in the codebase. The plan correctly describes the syntax but does not acknowledge this is the first `crontab` usage.

### `generate_briefing(session)` signature vs task pattern
Existing tasks (e.g., `src/aios/worker/tasks/articles.py:46`) create their own engine and session factory inside an `async def _run()` closure. The plan's `generate_briefing(session)` signature implies the session is passed in. These two patterns are incompatible — the plan must pick one.

### Event `source` values are assumptions
`Event.source` is a free-form `String(100)` (see `src/aios/models/event.py:41`). The plan assumes `"gmail"` and `"telegram"` are the actual stored values but does not verify this. If the Gmail workflow writes `"gmail_summary"` or `"gmail_webhook"`, the grouping will produce unexpected labels.

---

## Missing Error Handling and Edge Cases

### No idempotency guard
Celery Beat can fire duplicate tasks on restart, clock drift, or broker blips. No `UNIQUE` constraint on `period_start` or deduplication logic means duplicate rows and duplicate Telegram messages.

**Fix:** Add a `UNIQUE` constraint on `period_start`, or check for an existing briefing within the same period before inserting.

### Telegram truncation vs stored `body_text`
`TelegramService.send_message` (`src/aios/services/telegram.py:50-51`) truncates at 4096 chars. The briefing stores full `body_text` to the DB before dispatch. `GET /api/briefings/{id}` returns text that may differ from what was actually delivered.

**Fix:** Enforce the 4096-char limit in `format_briefing_message` before storage, not after.

### `send_telegram.delay()` failures not linked to briefing record
The dispatched sub-tasks have `max_retries=3`. If they fail permanently, the `Briefing` row appears successful in the dashboard even though the message was never received. No delivery status tracking.

**Fix:** Consider adding a `delivery_status` column to the `Briefing` model, or at minimum log a warning on dispatch failure.

### No guard on empty `telegram_bot_token`
`telegram_bot_token` defaults to `""` (`src/aios/config.py:37`). Without a guard, the task dispatches `send_telegram.delay()` calls that each make HTTP requests to `https://api.telegram.org/bot/sendMessage`, get 404s, and retry 3 times each.

**Fix:** Check `settings.telegram_bot_token` before dispatching.

### Empty `allowed_user_ids` sends nothing silently
If `settings.allowed_user_ids` is empty, the loop has zero iterations — briefing is generated and stored but never sent. No warning logged.

**Fix:** Log a warning when no recipients are configured.

### `engine.dispose()` missing
All existing tasks that create an async engine call `await engine.dispose()` before returning (e.g., `src/aios/worker/tasks/articles.py:85`). The plan omits this, which leaks connection pool resources on every task execution.

**Fix:** Include `await engine.dispose()` in the task's `_run()` closure, matching the existing pattern.

### Partial failure and DB session failure
The plan wraps each data query in `try/except` for graceful degradation. But if the DB session itself fails (connection drop), the exception propagates to the Celery task. With no `max_retries` specified, it defaults to 3 rapid retries, potentially creating multiple partial `Briefing` rows if earlier writes partially committed.

**Fix:** Specify `max_retries` and `retry_backoff` on the task. Ensure DB writes are atomic.

---

## Architectural Concerns

### Session creation pattern mismatch
The plan's service function `generate_briefing(session)` takes an injected session. But Celery tasks in this project create their own engine/session factory. Either the service creates its own DB resources (inconsistent with the signature) or the task passes one in (which is the actual pattern). The plan must be explicit about this.

### `GET /api/briefings/{id}` — missing 404 handling
The plan does not define behavior for non-existent IDs. Other routes (e.g., `src/aios/api/routes/articles.py:193`) use `scalar_one_or_none()` with an explicit 404. This pattern must be mirrored.

### List endpoint returns full `body_text`
`GET /api/briefings` returns full Markdown bodies for all results. At 7 briefings x ~4KB each this is ~28KB per call. Consider returning metadata only on the list endpoint, with full body on the detail endpoint.

---

## Timezone and Scheduling Concerns

### Period window anchoring
`period_start = now() - timedelta(hours=24)` is computed at execution time, not anchored to the nominal 07:00 UTC schedule. Worker queue latency (e.g., task runs at 07:05) shifts the window, causing overlap with the next day's briefing or gaps in coverage.

**Fix:** Anchor `period_start` to `today 07:00 UTC` and `period_end` to `yesterday 07:00 UTC`, regardless of actual execution time.

### Beat restart re-fires
The `celerybeat-schedule` file (untracked, visible in `git status`) persists last-run times. If deleted or corrupted on restart, Beat re-fires the briefing immediately, producing a duplicate. The idempotency guard (above) would mitigate this.

---

## Security

### Email subject sanitization
`ProcessedEmail.subject` is sourced from Gmail (external input). Subjects containing Telegram Markdown characters (`*`, `_`, `` ` ``, `[`) will cause rendering errors or malformed messages when interpolated into the briefing template.

**Fix:** Escape or strip Markdown special characters from email subjects before interpolation.

### Auth coverage (correct, but unstated)
Briefing endpoints are not in `PUBLIC_PATHS` or `PUBLIC_PREFIXES` (`src/aios/api/auth.py:29-40`), so they are auth-protected by default. The plan should state this explicitly.

---

## What's Correct

- Migration `down_revision = "b5e2f3a4d6c7"` matches current head
- `send_telegram` task is registered in the worker's include list
- UTC scheduling aligns with `celery_app` config (`timezone="UTC"`, `enable_utc=True`)
- Template-based approach (no LLM) is appropriate for structured data
- Fault-tolerant per-section design is sound in principle
