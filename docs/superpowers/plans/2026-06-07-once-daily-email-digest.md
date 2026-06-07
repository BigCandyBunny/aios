# Once-Daily Email Digest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop AIOS from sending several Telegram updates per day about email, and instead surface email once per day inside the existing 07:00 daily briefing.

**Architecture:** The `gmail-check` Celery Beat task (every 15 min) currently fetches unread mail, summarizes it with Claude, and notifies Telegram *on every cycle* with no de-duplication — so the same unread email is re-summarized and re-announced repeatedly. We change that task to be **ingest-only**: it fetches unread mail and records each genuinely-new message in the `processed_emails` table (which already exists but is never written), then stops. No per-cycle Telegram notification. The existing once-daily `daily-briefing` task already queries `processed_emails`; we enrich its Emails section so the daily digest lists each new email's sender, subject, and snippet. Net result: continuous ingestion, one consolidated update per day.

**Tech Stack:** Python 3.13, SQLAlchemy 2 (async), Alembic, Celery, pydantic-settings, pytest + anyio.

---

## Background / current-state facts (verified)

- `gmail-check` schedule: `src/aios/worker/beat_schedule.py:58-61`, interval `GMAIL_CHECK_INTERVAL_SECONDS=900` (`config.py:55`).
- Scheduled task: `src/aios/worker/tasks/gmail.py` runs `GmailSummaryWorkflow` (`src/aios/workflows/gmail_workflow.py`): `GmailFetchNode` → `SummarizeNode` → `NotifyNode` (Telegram).
- `GmailService.fetch_unread()` uses query `is:unread` and **never marks messages read** (`src/aios/services/gmail.py:158-183`). Scope is `gmail.readonly` (`gmail.py:22-25`) so we *cannot* mark-read without re-auth — de-dup must be table-based.
- `ProcessedEmail` model exists (`src/aios/models/email_tracker.py`) with columns `id, gmail_message_id, subject, processed_at`, but **nothing ever instantiates it** — verified by grep: only the class definition matches `ProcessedEmail(`.
- The daily briefing already reads `processed_emails`: `get_recent_email_activity()` (`src/aios/services/briefing.py:122-146`) returns count + up to 5 subjects, surfaced by `format_briefing_message()` (`briefing.py:239-244`). Because the table is empty, this section always shows `Processed: 0`.
- Daily briefing fires at `DAILY_BRIEFING_HOUR=7` **UTC** (`beat_schedule.py:82-88`, `config.py:65`) ≈ 09:00 Europe/Oslo in summer.
- Tests build the schema with `Base.metadata.create_all` (`tests/conftest.py:47`), so model column additions are picked up automatically in tests; the Alembic migration is only needed for the running Postgres.
- Latest Alembic head: `f9a6b7c8d2e3` (`alembic/versions/f9a6b7c8d2e3_homelab_schema.py`).

**Design decisions:**
- The 15-min `GmailSummaryWorkflow`/`SummarizeNode`/`NotifyNode` classes are **left in place** (still unit-tested, reusable for a future on-demand "check my mail" command) but are **no longer wired to Beat**. We do not delete them in this plan.
- De-dup is by `gmail_message_id`, not mark-read (readonly scope).
- We store `sender` and `snippet` per email (snippet is already fetched, free). We do **not** store full bodies — YAGNI. The optional Claude daily-summary (Task 6) works from snippets.

---

### Task 1: Add `sender` and `snippet` columns to `processed_emails`

**Files:**
- Modify: `src/aios/models/email_tracker.py`
- Create: `alembic/versions/a1b2c3d4e5f6_processed_email_sender_snippet.py`
- Test: `tests/test_email_tracker.py` (create)

- [ ] **Step 1: Write the failing test**

Create `tests/test_email_tracker.py`:

```python
"""Tests for the ProcessedEmail model.

Author: Leif Naess
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.email_tracker import ProcessedEmail


class TestProcessedEmailModel:
    """Tests for the ProcessedEmail ORM model.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_persists_sender_and_snippet(self, session: AsyncSession) -> None:
        """ProcessedEmail stores sender and snippet alongside subject."""
        row = ProcessedEmail(
            gmail_message_id="m1",
            subject="Hello",
            sender="alice@example.com",
            snippet="This is the start of the email body...",
            processed_at=datetime.now(UTC),
        )
        session.add(row)
        await session.commit()

        loaded = (
            await session.execute(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "m1")
            )
        ).scalar_one()
        assert loaded.sender == "alice@example.com"
        assert loaded.snippet == "This is the start of the email body..."

    @pytest.mark.anyio
    async def test_sender_and_snippet_default_null(self, session: AsyncSession) -> None:
        """Both new columns are nullable so legacy-shaped rows stay valid."""
        row = ProcessedEmail(gmail_message_id="m2", subject="No extras")
        session.add(row)
        await session.commit()

        loaded = (
            await session.execute(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "m2")
            )
        ).scalar_one()
        assert loaded.sender is None
        assert loaded.snippet is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_email_tracker.py -v`
Expected: FAIL with `TypeError: 'sender' is an invalid keyword argument for ProcessedEmail` (the assertion is never reached — the model lacks the column).

- [ ] **Step 3: Add the columns to the model**

In `src/aios/models/email_tracker.py`, update the import line and add two columns. Replace:

```python
from sqlalchemy import DateTime, String, func
```

with:

```python
from sqlalchemy import DateTime, String, Text, func
```

Then, immediately after the `subject` column (line 29), add:

```python
    sender: Mapped[str | None] = mapped_column(String(255), nullable=True)
    snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_email_tracker.py -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Write the Alembic migration**

Create `alembic/versions/a1b2c3d4e5f6_processed_email_sender_snippet.py`:

```python
"""add sender and snippet to processed_emails

Revision ID: a1b2c3d4e5f6
Revises: f9a6b7c8d2e3
Create Date: 2026-06-07 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "f9a6b7c8d2e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add sender and snippet columns so the daily digest can list emails.

    Both nullable so existing rows (if any) stay valid with NULL.
    """
    op.add_column(
        "processed_emails",
        sa.Column("sender", sa.String(255), nullable=True),
    )
    op.add_column(
        "processed_emails",
        sa.Column("snippet", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Drop the sender and snippet columns."""
    op.drop_column("processed_emails", "snippet")
    op.drop_column("processed_emails", "sender")
```

- [ ] **Step 6: Verify the migration chain is linear**

Run: `uv run alembic heads`
Expected: a single head `a1b2c3d4e5f6 (head)`. If two heads appear, the `down_revision` is wrong — fix it to the prior head.

- [ ] **Step 7: Commit**

```bash
git add src/aios/models/email_tracker.py alembic/versions/a1b2c3d4e5f6_processed_email_sender_snippet.py tests/test_email_tracker.py
git commit -m "feat: add sender/snippet columns to processed_emails for daily digest"
```

---

### Task 2: `record_new_emails` service — de-dup and persist

**Files:**
- Create: `src/aios/services/email_ingest.py`
- Test: `tests/test_email_ingest.py` (create)

- [ ] **Step 1: Write the failing test**

Create `tests/test_email_ingest.py`:

```python
"""Tests for idempotent Gmail ingestion.

Author: Leif Naess
"""

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.email_tracker import ProcessedEmail
from aios.services.email_ingest import record_new_emails
from aios.services.gmail import EmailMessage


def _email(message_id: str) -> EmailMessage:
    """Build an EmailMessage with the given id."""
    return EmailMessage(
        message_id=message_id,
        subject=f"Subject {message_id}",
        sender=f"{message_id}@example.com",
        body="body text",
        snippet=f"snippet for {message_id}",
    )


class TestRecordNewEmails:
    """Tests for record_new_emails.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_records_new_emails(self, session: AsyncSession) -> None:
        """All emails are persisted when none have been seen before."""
        new = await record_new_emails(session, [_email("a"), _email("b")])

        assert {e.message_id for e in new} == {"a", "b"}
        total = (await session.execute(select(func.count(ProcessedEmail.id)))).scalar_one()
        assert total == 2
        row = (
            await session.execute(
                select(ProcessedEmail).where(ProcessedEmail.gmail_message_id == "a")
            )
        ).scalar_one()
        assert row.sender == "a@example.com"
        assert row.snippet == "snippet for a"

    @pytest.mark.anyio
    async def test_skips_already_recorded(self, session: AsyncSession) -> None:
        """Emails whose message_id is already stored are not re-recorded."""
        session.add(ProcessedEmail(gmail_message_id="a", subject="old"))
        await session.commit()

        new = await record_new_emails(session, [_email("a"), _email("b")])

        assert [e.message_id for e in new] == ["b"]
        total = (await session.execute(select(func.count(ProcessedEmail.id)))).scalar_one()
        assert total == 2  # "a" (pre-existing) + "b" (new), not 3

    @pytest.mark.anyio
    async def test_empty_input(self, session: AsyncSession) -> None:
        """Empty input returns empty and writes nothing."""
        new = await record_new_emails(session, [])

        assert new == []
        total = (await session.execute(select(func.count(ProcessedEmail.id)))).scalar_one()
        assert total == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_email_ingest.py -v`
Expected: FAIL at import with `ModuleNotFoundError: No module named 'aios.services.email_ingest'`.

- [ ] **Step 3: Implement the service**

Create `src/aios/services/email_ingest.py`:

```python
"""Idempotent Gmail ingestion — records newly seen emails in processed_emails.

The scheduled gmail-check task calls this each cycle. De-duplication by
``gmail_message_id`` ensures the same unread email — re-fetched by every Beat
cycle until the user reads it — is recorded only once, so the daily briefing
reports it once and no Claude budget is spent re-summarizing it.

Author: Leif Naess
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aios.models.email_tracker import ProcessedEmail
from aios.services.gmail import EmailMessage

logger = logging.getLogger(__name__)


async def record_new_emails(
    session: AsyncSession, emails: list[EmailMessage]
) -> list[EmailMessage]:
    """Persist not-yet-seen emails to processed_emails; return the new ones.

    Author: Leif Naess

    Args:
        session: Async database session.
        emails: Emails fetched from Gmail this cycle.

    Returns:
        The subset of ``emails`` that were newly recorded (not seen before).
    """
    if not emails:
        return []

    incoming_ids = [e.message_id for e in emails]
    existing_stmt = select(ProcessedEmail.gmail_message_id).where(
        ProcessedEmail.gmail_message_id.in_(incoming_ids)
    )
    existing = {row[0] for row in (await session.execute(existing_stmt)).all()}

    new_emails = [e for e in emails if e.message_id not in existing]
    for email in new_emails:
        session.add(
            ProcessedEmail(
                gmail_message_id=email.message_id,
                subject=email.subject[:500],
                sender=email.sender[:255],
                snippet=email.snippet,
            )
        )
    await session.commit()
    logger.info(
        "Gmail ingest: recorded %d new emails (%d already seen)",
        len(new_emails),
        len(existing),
    )
    return new_emails
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_email_ingest.py -v`
Expected: PASS (3 passed).

- [ ] **Step 5: Commit**

```bash
git add src/aios/services/email_ingest.py tests/test_email_ingest.py
git commit -m "feat: record_new_emails service for idempotent Gmail ingestion"
```

---

### Task 3: Add `ingest_unread_emails` and rewire the `check_gmail` task to ingest-only

**Files:**
- Modify: `src/aios/services/email_ingest.py`
- Modify: `src/aios/worker/tasks/gmail.py`
- Test: `tests/test_email_ingest.py`

The Celery task body is thin IO glue (constructs settings/engine, calls `asyncio.run`), so per CLAUDE.md we extract the logic into a testable async seam `ingest_unread_emails` and test *that*; the task becomes a thin wrapper.

- [ ] **Step 1: Write the failing test for the seam**

Append to `tests/test_email_ingest.py`:

```python
from unittest.mock import MagicMock


class TestIngestUnreadEmails:
    """Tests for the fetch+record seam used by the Celery task.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_fetches_then_records_only_new(self, session: AsyncSession) -> None:
        """ingest_unread_emails fetches via Gmail and records new ones."""
        from aios.services.email_ingest import ingest_unread_emails

        session.add(ProcessedEmail(gmail_message_id="a", subject="old"))
        await session.commit()

        gmail = MagicMock()
        gmail.fetch_unread.return_value = [_email("a"), _email("b"), _email("c")]

        new = await ingest_unread_emails(session, gmail, max_results=10)

        gmail.fetch_unread.assert_called_once_with(max_results=10)
        assert {e.message_id for e in new} == {"b", "c"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_email_ingest.py::TestIngestUnreadEmails -v`
Expected: FAIL with `ImportError: cannot import name 'ingest_unread_emails'`.

- [ ] **Step 3: Implement the seam**

Append to `src/aios/services/email_ingest.py` (add `GmailService` to the existing gmail import line — change `from aios.services.gmail import EmailMessage` to `from aios.services.gmail import EmailMessage, GmailService`):

```python
async def ingest_unread_emails(
    session: AsyncSession, gmail: GmailService, max_results: int = 10
) -> list[EmailMessage]:
    """Fetch unread Gmail and record any not seen before.

    Author: Leif Naess

    Args:
        session: Async database session.
        gmail: Gmail client.
        max_results: Max unread messages to fetch per cycle.

    Returns:
        The newly-recorded emails (empty if nothing new).
    """
    emails = gmail.fetch_unread(max_results=max_results)
    return await record_new_emails(session, emails)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_email_ingest.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Rewrite the Celery task to ingest-only**

Replace the entire contents of `src/aios/worker/tasks/gmail.py` with:

```python
"""Celery task for Gmail ingestion.

Fetches unread Gmail and records newly-seen messages in processed_emails.
Notification is intentionally NOT sent here — email is surfaced once per day
by the daily briefing (aios.worker.tasks.briefing). This task runs every
GMAIL_CHECK_INTERVAL_SECONDS purely to capture mail (with de-dup) before the
user reads or archives it.

Author: Leif Naess
"""

import asyncio
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="aios.worker.tasks.gmail.check_gmail", bind=True, max_retries=3)
def check_gmail(self: object) -> dict[str, object]:
    """Fetch unread Gmail and record new messages for the daily briefing.

    Triggered by Celery Beat. Idempotent via processed_emails de-dup — the
    same unread email seen across many cycles is recorded only once.

    Author: Leif Naess
    """
    from aios.config import Settings
    from aios.database import create_engine, create_session_factory
    from aios.services.email_ingest import ingest_unread_emails
    from aios.services.gmail import GmailService

    settings = Settings()  # type: ignore[call-arg]

    gmail = GmailService(
        client_secret_path=settings.google_client_secret_path,
        token_path=settings.google_token_path,
        encryption_key=settings.token_encryption_key,
    )

    async def _run() -> int:
        engine = create_engine(settings.database_url)
        session_factory = create_session_factory(engine)
        try:
            async with session_factory() as session:
                new_emails = await ingest_unread_emails(session, gmail, max_results=10)
            return len(new_emails)
        finally:
            await engine.dispose()

    new_count = asyncio.run(_run())

    logger.info("Gmail check complete: %d new emails recorded", new_count)
    return {"success": True, "new_emails": new_count}
```

- [ ] **Step 6: Verify the task import path and Gmail workflow tests still pass**

Run: `uv run pytest tests/test_gmail_workflow.py tests/test_email_ingest.py -v`
Expected: PASS — `test_gmail_workflow.py` is untouched (the workflow classes still exist and are still tested; they are simply no longer called by Beat).

- [ ] **Step 7: Commit**

```bash
git add src/aios/services/email_ingest.py src/aios/worker/tasks/gmail.py tests/test_email_ingest.py
git commit -m "feat: make gmail-check ingest-only (no per-cycle Telegram notify)"
```

---

### Task 4: Enrich the daily briefing Emails section with sender + subject + snippet

**Files:**
- Modify: `src/aios/services/briefing.py`
- Test: `tests/test_briefing.py`

`EmailStats` currently carries `count` + `subjects: list[str]`. We add a structured `entries` list (sender, subject, snippet) while keeping `subjects` for backward compatibility with existing formatter tests.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_briefing.py`. First add this import near the top with the other `aios.services.briefing` imports (extend the existing `from aios.services.briefing import (...)` block to also import `EmailEntry`):

```python
from aios.services.briefing import EmailEntry  # add to the existing briefing import block
```

Then append these test classes:

```python
class TestEmailEntriesInActivity:
    """Tests that get_recent_email_activity returns structured entries.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_returns_entries_with_sender_and_snippet(
        self, session: AsyncSession
    ) -> None:
        """Entries carry sender, subject, and snippet, newest first."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)
        session.add(
            ProcessedEmail(
                gmail_message_id="m1",
                subject="Invoice",
                sender="billing@vendor.com",
                snippet="Your invoice is ready",
                processed_at=now - timedelta(hours=1),
            )
        )
        await session.commit()

        stats = await get_recent_email_activity(session, since)

        assert stats.count == 1
        assert len(stats.entries) == 1
        entry = stats.entries[0]
        assert entry.sender == "billing@vendor.com"
        assert "Invoice" in entry.subject
        assert entry.snippet == "Your invoice is ready"

    @pytest.mark.anyio
    async def test_entries_limited_to_ten(self, session: AsyncSession) -> None:
        """At most 10 entries are returned even if more exist."""
        now = datetime.now(UTC)
        since = now - timedelta(hours=24)
        for i in range(12):
            session.add(
                ProcessedEmail(
                    gmail_message_id=f"m{i}",
                    subject=f"Subject {i}",
                    sender=f"s{i}@x.com",
                    snippet=f"snip {i}",
                    processed_at=now - timedelta(minutes=i),
                )
            )
        await session.commit()

        stats = await get_recent_email_activity(session, since)

        assert stats.count == 12
        assert len(stats.entries) == 10


class TestEmailEntriesInMessage:
    """Tests that the formatted briefing renders email entries.

    Author: Leif Naess
    """

    def test_renders_sender_and_subject(self) -> None:
        """Formatted message lists each email's sender and subject."""
        now = datetime.now(UTC)
        message = format_briefing_message(
            article_stats=ArticleStats(),
            email_stats=EmailStats(
                count=1,
                entries=[
                    EmailEntry(
                        sender="billing@vendor.com",
                        subject="Invoice ready",
                        snippet="Your invoice is ready",
                    )
                ],
            ),
            chat_count=0,
            event_counts={},
            period_start=now - timedelta(days=1),
            period_end=now,
        )

        assert "billing@vendor.com" in message
        assert "Invoice ready" in message
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_briefing.py::TestEmailEntriesInActivity tests/test_briefing.py::TestEmailEntriesInMessage -v`
Expected: FAIL — `ImportError: cannot import name 'EmailEntry'`.

- [ ] **Step 3: Add `EmailEntry` and extend `EmailStats`**

In `src/aios/services/briefing.py`, replace the `EmailStats` dataclass (lines 42-50) with:

```python
@dataclass
class EmailEntry:
    """A single email recorded in the reporting period.

    Author: Leif Naess
    """

    sender: str
    subject: str
    snippet: str


@dataclass
class EmailStats:
    """Email processing statistics for a time period.

    Author: Leif Naess
    """

    count: int = 0
    subjects: list[str] = field(default_factory=list)
    entries: list[EmailEntry] = field(default_factory=list)
```

- [ ] **Step 4: Populate `entries` in `get_recent_email_activity`**

In `src/aios/services/briefing.py`, replace the body of `get_recent_email_activity` (the part from the `subjects_stmt = (` assignment through `return EmailStats(...)`, lines 137-146) with:

```python
    entries_stmt = (
        select(
            ProcessedEmail.sender,
            ProcessedEmail.subject,
            ProcessedEmail.snippet,
        )
        .where(ProcessedEmail.processed_at >= since)
        .order_by(ProcessedEmail.processed_at.desc())
        .limit(10)
    )
    rows = (await session.execute(entries_stmt)).all()
    entries = [
        EmailEntry(
            sender=escape_telegram_markdown((sender or "unknown")[:100]),
            subject=escape_telegram_markdown((subject or "(no subject)")[:100]),
            snippet=escape_telegram_markdown((snippet or "")[:140]),
        )
        for sender, subject, snippet in rows
    ]
    subjects = [e.subject for e in entries[:5]]

    return EmailStats(count=count, subjects=subjects, entries=entries)
```

- [ ] **Step 5: Render entries in `format_briefing_message`**

In `src/aios/services/briefing.py`, replace the Emails block in `format_briefing_message` (lines 239-244, the `lines.append("*Emails*")` through the subjects loop) with:

```python
        # Emails
        lines.append("*Emails*")
        lines.append(f"  Processed: {email_stats.count}")
        for entry in email_stats.entries:
            lines.append(f"  - *{entry.subject}* — {entry.sender}")
            if entry.snippet:
                lines.append(f"    {entry.snippet}")
        lines.append("")
```

- [ ] **Step 6: Run the full briefing test file**

Run: `uv run pytest tests/test_briefing.py -v`
Expected: PASS — including the pre-existing `test_counts_and_subjects` and `test_limits_to_five_subjects` (the `subjects` field is preserved) and the formatter tests at lines ~277/296/309 (they construct `EmailStats(count=..., subjects=...)`, which still works because `entries` defaults to empty).

- [ ] **Step 7: Commit**

```bash
git add src/aios/services/briefing.py tests/test_briefing.py
git commit -m "feat: daily briefing lists email sender/subject/snippet per email"
```

---

### Task 5: Documentation and timezone note

**Files:**
- Modify: `.env.example`
- Modify: `CLAUDE.md` (project status note)

No code; this records the behavior change and the timing knob so an operator understands why updates are now once-daily and how to move the time.

- [ ] **Step 1: Document the briefing-time knob in `.env.example`**

In `.env.example`, after line 28 (`GMAIL_CHECK_INTERVAL_SECONDS=900`), add:

```bash
# gmail-check now only INGESTS unread mail (records it for the daily briefing);
# it no longer sends a Telegram message every cycle. Email is surfaced once a
# day by the daily briefing below.

# Daily briefing time (UTC). 07:00 UTC is ~09:00 Europe/Oslo in summer.
DAILY_BRIEFING_HOUR=7
DAILY_BRIEFING_MINUTE=0
```

- [ ] **Step 2: Note the behavior change in `CLAUDE.md`**

In `CLAUDE.md`, under the Project Status table, add a line beneath the table:

```markdown
**Email cadence:** `gmail-check` ingests unread mail every `GMAIL_CHECK_INTERVAL_SECONDS` into `processed_emails` (de-duplicated); it sends no per-cycle Telegram message. Email is surfaced once per day in the daily briefing (`DAILY_BRIEFING_HOUR` UTC).
```

- [ ] **Step 3: Run the whole suite as a regression gate**

Run: `uv run pytest`
Expected: all tests pass (the prior 396 + the new email-tracker/ingest/briefing tests). If any Gmail-notify test elsewhere assumed per-cycle Telegram, update it to the ingest-only contract.

- [ ] **Step 4: Lint, format, type-check**

Run:
```bash
uv run ruff format .
uv run ruff check . --fix
uv run pyright
```
Expected: clean.

- [ ] **Step 5: Commit**

```bash
git add .env.example CLAUDE.md
git commit -m "docs: document once-daily email cadence and briefing-time knob"
```

---

### Task 6 (OPTIONAL): Add a one-shot Claude summary of the day's email to the briefing

Independently shippable. Restores the Claude summarization the old per-cycle path provided, but produces **one** summary per day from the stored snippets. Skip if the sender/subject/snippet list (Task 4) is enough.

**Files:**
- Modify: `src/aios/services/briefing.py`
- Modify: `src/aios/worker/tasks/briefing.py`
- Test: `tests/test_briefing.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_briefing.py`:

```python
from unittest.mock import AsyncMock


class TestEmailDailySummary:
    """Tests for the optional daily Claude email summary.

    Author: Leif Naess
    """

    @pytest.mark.anyio
    async def test_summarizes_period_emails(self) -> None:
        """summarize_email_entries calls Claude once over all entries."""
        from aios.services.briefing import summarize_email_entries

        claude = AsyncMock()
        claude.asummarize_batch = AsyncMock(return_value="Two invoices and a newsletter.")
        entries = [
            EmailEntry(sender="a@x.com", subject="Invoice 1", snippet="due soon"),
            EmailEntry(sender="b@x.com", subject="News", snippet="weekly digest"),
        ]

        summary = await summarize_email_entries(claude, entries)

        assert summary == "Two invoices and a newsletter."
        claude.asummarize_batch.assert_awaited_once()

    @pytest.mark.anyio
    async def test_no_entries_returns_empty(self) -> None:
        """No emails → no Claude call, empty summary."""
        from aios.services.briefing import summarize_email_entries

        claude = AsyncMock()
        summary = await summarize_email_entries(claude, [])

        assert summary == ""
        claude.asummarize_batch.assert_not_called()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_briefing.py::TestEmailDailySummary -v`
Expected: FAIL — `ImportError: cannot import name 'summarize_email_entries'`.

- [ ] **Step 3: Implement `summarize_email_entries`**

In `src/aios/services/briefing.py`, add (after the `EmailEntry`/`EmailStats` dataclasses). It builds the dict shape `ClaudeService.asummarize_batch` expects (`sender`, `subject`, `body`), using the stored snippet as the body:

```python
async def summarize_email_entries(claude: object, entries: list["EmailEntry"]) -> str:
    """Produce one Claude summary covering all of the period's emails.

    Uses the stored snippet as the body — we do not persist full bodies.

    Author: Leif Naess

    Args:
        claude: A ClaudeService (or compatible) with ``asummarize_batch``.
        entries: Email entries for the reporting period.

    Returns:
        A single summary string, or "" when there are no entries.
    """
    if not entries:
        return ""
    payload = [
        {"sender": e.sender, "subject": e.subject, "body": e.snippet}
        for e in entries
    ]
    return await claude.asummarize_batch(payload)  # type: ignore[attr-defined]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_briefing.py::TestEmailDailySummary -v`
Expected: PASS (2 passed).

- [ ] **Step 5: Wire the summary into the briefing task**

In `src/aios/worker/tasks/briefing.py`, inside `_run()`, after the briefing is generated and before delivery, build the Claude summary and prepend it to the message. Replace the block that currently reads:

```python
        # Generate and persist the briefing
        async with session_factory() as session:
            briefing = await generate_briefing(session)
            session.add(briefing)
            await session.commit()
            briefing_id = briefing.id
            body_text = briefing.body_text
```

with:

```python
        from aios.services.briefing import (
            get_recent_email_activity,
            summarize_email_entries,
        )
        from aios.services.claude import ClaudeService
        from aios.services.model_router import ModelRouter

        # Generate and persist the briefing
        async with session_factory() as session:
            briefing = await generate_briefing(session)
            session.add(briefing)
            await session.commit()
            briefing_id = briefing.id
            body_text = briefing.body_text

            email_stats = await get_recent_email_activity(session, period_start)

        email_summary = ""
        if email_stats.entries:
            try:
                router = ModelRouter.from_settings(settings)
                claude = ClaudeService(api_key=settings.anthropic_api_key, router=router)
                email_summary = await summarize_email_entries(claude, email_stats.entries)
            except Exception:
                logger.exception("Failed to generate daily email summary")

        if email_summary:
            body_text = f"*Email summary*\n{email_summary}\n\n{body_text}"
```

- [ ] **Step 6: Run the briefing tests**

Run: `uv run pytest tests/test_briefing.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/aios/services/briefing.py src/aios/worker/tasks/briefing.py tests/test_briefing.py
git commit -m "feat: optional one-shot Claude email summary in daily briefing"
```

---

## Self-review notes

- **Spec coverage:** (a) stop multiple daily updates → Task 3 removes per-cycle notify; (b) de-dup so the same mail isn't re-processed → Task 2; (c) make the once-daily briefing's email section useful → Tasks 1+4; (d) optional richer Claude summary → Task 6; (e) timezone/operability → Task 5.
- **Type consistency:** `EmailEntry(sender, subject, snippet)` is defined in Task 4 and used identically in Tasks 4 and 6. `record_new_emails`/`ingest_unread_emails` signatures are consistent across Tasks 2-3. `summarize_email_entries(claude, entries)` matches between Task 6 steps. `ClaudeService.asummarize_batch(list[dict])` matches the real signature (`claude.py:181`).
- **Left intact:** `GmailSummaryWorkflow`, `SummarizeNode`, `NotifyNode` and `tests/test_gmail_workflow.py` are unchanged — verify they still pass in Task 3 Step 6.
- **Migration:** required only for the running Postgres; tests use `create_all`. Run `uv run alembic upgrade head` against the deployed DB at release.
- **Not in scope (noted):** retention/cleanup of `processed_emails` (table grows unbounded); re-introducing real-time alerts behind a flag.
