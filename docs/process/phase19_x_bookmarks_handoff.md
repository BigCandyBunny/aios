# Phase 19 — X.com Bookmarks → Notion Inbox — Handoff

**Status:** Feature built and unit-tested. **Not deployed, not run end-to-end.**
Blocked on a deployment-model decision (see "Open questions").

_Last session: 2026-06-07._

---

## 1. The goal (overarching context)

Automate what is today a manual Chrome-extension workflow ("X to Notion"), so
bookmarked X.com articles flow into the knowledge hub used for web-search context:

```
  X.com bookmarks
        │   ← TODAY: manual "X to Notion" Chrome extension
        │   ← PHASE 19: automated hourly sync (this work)
        ▼
  Notion "Inbox" database  ◄── source of truth / knowledge home
        │   ← EXISTING: notion-sync (read-only, every 6h) — already built
        ▼
  AIOS articles table → summarize → context-hub sync
        ▼
  aios-context repo (git@github.com:BigCandyBunny/aios-context.git)  ◄── web-search context
```

**Phase 19 only builds the first hop** (X bookmarks → Notion Inbox). Everything
downstream already exists and carries bookmarks the rest of the way — *provided*
the read-sync is pointed at the Inbox (see config below).

---

## 2. What was built (all green, lint + pyright clean)

| File | Purpose |
|------|---------|
| `src/aios/models/bookmark_tracker.py` | `ProcessedBookmark` model — `tweet_id` unique, nullable `notion_page_id` (the at-least-once gate) |
| `src/aios/services/twitter.py` | `Bookmark` dataclass + `BookmarkProvider` protocol (the provider seam) |
| `src/aios/services/x_provider.py` | `XApiProvider` — OAuth2 PKCE, incremental fetch, encrypted token, manual-paste authorize |
| `src/aios/services/notion_writer.py` | `NotionWriter` — **create-only** `POST /v1/pages` into Inbox |
| `src/aios/services/bookmark_ingest.py` | `filter_unsynced`, `mark_synced`, `get/set_since_id`, `ingest_bookmarks` (orchestration) |
| `src/aios/worker/tasks/twitter.py` | `sync_bookmarks` Celery task (thin glue) |
| `alembic/versions/b9c4d1e7f3a2_add_processed_bookmarks.py` | migration for `processed_bookmarks` |
| `scripts/authorize_x.py` | one-time OAuth2 authorization CLI |
| `scripts/sync_bookmarks_once.py` | **NOT YET WRITTEN** — validation script was interrupted (see §6) |
| `tests/test_bookmark_ingest.py` (5), `test_notion_writer.py` (4), `test_x_provider.py` (7), `test_bookmark_sync.py` (3) | **19 tests passing** |

Wiring also done:
- `src/aios/config.py` — added `twitter_*`, `notion_inbox_database_id`, `schedule_twitter_bookmarks`.
- `src/aios/worker/celery_app.py` — registered `aios.worker.tasks.twitter` in `include`.
- `src/aios/worker/beat_schedule.py` — added `twitter-bookmarks-sync` (hourly, `SCHEDULE_TWITTER_BOOKMARKS`).
- `pyproject.toml` — added `requests-oauthlib>=2.0` (explicit; was transitive).

**Verification run last session:** all 19 Phase-19 tests pass; `ruff check` clean;
`pyright` 0 errors; task registered in Celery app; Beat entry present; full suite
collects (513 tests) except 2 **pre-existing** errors in `test_article_scraper.py` /
`test_article_reading_list.py` due to missing `bs4` — unrelated to Phase 19.

---

## 3. Key design decisions (and why)

- **Official X API, not scraping.** Bookmarks are private; only the OAuth2 user-context
  API (or cookie-replay scrapers) can read them. API is ToS-compliant, stable, and now
  cheap (~$0.001/bookmark "Owned Reads"). twikit kept as a future fallback via the seam.
- **Create-only Notion writer.** Only method that hits the network is `POST /v1/pages`.
  No update/delete/archive exists → structurally cannot harm existing Inbox docs.
- **Inbox schema mapping:** `Name`(title)←tweet text, `URL`←permalink, `Date`←created_at,
  `Tags`←`["X Bookmark"]` (distinguishes/filters bookmarks), media URLs as body **text**.
- **At-least-once into Notion.** A bookmark is "done" only once `notion_page_id` is set;
  a failed write leaves NULL and is retried next cycle (no silent drop).
- **Incremental `since_id`** in `sync_metadata` bounds each cycle to *new* bookmarks
  (keeps API cost ~$0; first run backfills all, capped at 50 pages / 5000).
- **Manual-paste auth** (not a local callback server) — robust across browsers/SSH.
- **`OAUTHLIB_INSECURE_TRANSPORT=1`** set inside `authorize()` — required because the
  loopback callback is `http://127.0.0.1`; token endpoint + API calls remain https.

---

## 4. Configuration / auth state

**`.env` (user maintains directly — do NOT edit `.env.example`, per user preference):**
- `TWITTER_CLIENT_ID`, `TWITTER_CLIENT_SECRET` — set (rotated last session; 34/50 chars).
- `TWITTER_USER_ID=4185892713` — set, **verified** against `/2/users/me` (`@LeifNaess`).
- `NOTION_API_KEY`, `NOTION_INBOX_DATABASE_ID` — set (Inbox id `764b413c…`, 32 chars).
- `NOTION_DATABASE_ID` — set to the **same** Inbox id (activates read-sync round-trip).
- `TWITTER_TOKEN_PATH=credentials/twitter_token.json` — token **saved, with refresh_token**,
  scopes `users.read tweet.read offline.access bookmark.read`. Auth fully working.
- ⚠️ `TOKEN_ENCRYPTION_KEY` is **empty** → the X (and Gmail) token is stored as **plaintext**.
  Recommend generating a Fernet key before relying on it:
  `uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`

**X developer app:** OAuth 2.0 confidential client; callback `http://127.0.0.1:8765/callback`;
Website URL set; Read permission. (Earlier "Something went wrong" was a blanked callback URI.)

---

## 5. THE BLOCKER — open questions for tomorrow

The session stalled because the **deployment model was never established**, and a
local SQLite stopgap was (rightly) rejected as below standard. AIOS is a fully
**Dockerized** system (compose: postgres/redis/app/celery-worker/celery-beat/caddy;
CI/CD auto-deploy from the repo). **This Mac has no Docker** (no Docker Desktop,
no colima/podman). Homebrew `postgres`/`redis` are installed but not running.

**Questions to answer before deciding how to "go live":**
1. **Where does AIOS actually run in production?** A server/VPS with Docker where
   `docker compose up` / `deploy.yml` runs the live stack — with this Mac as just a
   dev box? Or is this Mac meant to be the host?
2. **How have phases 0–18 been deployed?** Push-to-`main` → GitHub Actions auto-deploy,
   or a manual `docker compose up -d --build` on the host?
3. Given #1/#2, the real completion path is almost certainly: **commit → push → CI →
   deploy on the Docker host → `alembic upgrade head` there → Beat runs the sync** —
   *not* running anything on this laptop. Confirm this and we execute it.

---

## 6. Immediate next steps (tomorrow)

1. **Answer §5** to fix the deploy target.
2. If deploying via repo/CI: review the diff, **commit Phase 19** (branch off `main`),
   push, let CI run, deploy, run the migration on the host, confirm Beat scheduled.
3. **First run is a backfill** — decide: validate a small batch first (the interrupted
   `scripts/sync_bookmarks_once.py --limit 5` was meant for this; finish it on whatever
   substrate is real), or let the first scheduled run pull everything (≤5000).
4. Consider setting `TOKEN_ENCRYPTION_KEY` (see §4) before production use.
5. Optional: run `/code-challenge` on the diff before shipping (risky: OAuth, external
   writes, API spend, untrusted tweet input) — matches the user's CLAUDE.md gate.

---

## 7. Gotchas discovered this session (don't re-trip)

- `uv sync` **without** `--all-extras` prunes dev tooling (ruff/pyright/pytest). Use
  `uv sync --all-extras`.
- `docker compose up` requires `.env` to exist (`env_file: .env` + `:?`-required
  `POSTGRES_PASSWORD`/`REDIS_PASSWORD`).
- In-container Redis/Postgres ports are pinned via compose `environment:` (6379/5432);
  `.env`'s `REDIS_PORT=6380`/`POSTGRES_PORT=5434` only set the host-published ports.
- The string in an X OAuth `code` contains a **timestamp**, not the user id — the real
  id comes from `/2/users/me` after exchange.
