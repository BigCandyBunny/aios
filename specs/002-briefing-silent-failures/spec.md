# Sprint 002 — Briefing Silent Failures

Status: active   Updated: 2026-09-25

## Outcome

The daily briefing reports what actually happened in the last 24 hours. Gmail and Drive sync
run again on `.28` (they have failed on every run since 2026-08-14), summarization no longer
records empty GLM responses as "0 usable lines", and the `Pipeline: N failed` line counts only
the period, not every failure since April. A worker that cannot read its token fails with a
named error instead of trying to open a browser.

## Acceptance criteria

- [x] `GmailService._load_credentials` loads a plaintext token when a key is configured, and
      re-saves it encrypted; `XApiProvider._load_token` does the same
- [x] `GmailService.authorize()` raises `GmailAuthError` outside an interactive context; the
      browser flow only runs with `interactive=True`; `check_gmail` does not autoretry it
- [x] `scripts/authorize_gmail.py` saves through `GmailService`, honouring `TOKEN_ENCRYPTION_KEY`
- [x] `ModelRouter._call_openrouter` sends `reasoning: {enabled: false}` when `think=False`,
      records `finish_reason`, and warns on empty content
- [x] `summarize_pending` marks articles with an empty body FAILED without an LLM call
- [x] `get_recent_article_stats.failed` counts only articles updated since `since`
- [x] `summarize_pending` closes the router's HTTP clients inside the event loop (no
      `Event loop is closed` in the worker log)
- [ ] Deployed on `.28`: `gmail-check` and `google-drive-sync` succeed; the 11 reset articles
      summarize; briefing #148+ shows period-scoped counts
- [x] A task that cannot authenticate (`GmailAuthError`, `XAuthError`) sends one Telegram alert
      per task per day to every allowed user, then fails without autoretry
- [x] A rejected Notion token (401/403) raises `NotionAuthError` from both the sync reader and
      the Inbox writer, escapes the per-database and per-bookmark isolation, and is alerted
      from `sync_notion_pages` and `sync_bookmarks`

## Scope / non-goals

- In: `services/gmail.py`, `services/x_provider.py`, `services/model_router.py`,
  `services/briefing.py`, `worker/tasks/{gmail,articles}.py`, `scripts/authorize_gmail.py`.
- In (added 2026-09-11): wiring `AlertService` to task auth failures.
- Out: auth alerts for the articles, briefing and agent tasks (model-provider keys); the nine
  April Medium download failures (real, old, left as they are); moving `.28` from `ci/one-gate-command` to `main`
  happens as part of the deploy, not as code.

## Approach

Findings and evidence: `~/.claude/plans/i-have-had-problems-lively-frost.md`. Reproduced the
summarizer fault on `.28` against article 10137: `max_tokens=500` → `finish_reason=length`,
`content_len=0`, `reasoning_tokens=500`; with `extra_body={"reasoning": {"enabled": false}}` →
`finish_reason=stop`, 742 chars, 125 completion tokens.

## Tasks

- [x] gmail.py: plaintext migration, `interactive` flag, `GmailAuthError`
- [x] x_provider.py: plaintext migration
- [x] authorize_gmail.py: save via service
- [x] model_router.py: `think` on OpenRouter path, `finish_reason`, empty-content warning, `aclose`
- [x] articles.py: skip empty bodies, router inside the loop, `finally` cleanup
- [x] briefing.py: `since` on failed count
- [x] PR #12, merge, deploy on `.28`, reset the 11 articles, verify manual runs
- [x] alerting.py + AlertService.auth_failure, wired into gmail / google_drive / twitter tasks
- [ ] Verify briefing #148 (2026-09-12 05:30 UTC)

## Verification

`make check` green. On `.28` after deploy: worker log shows `sync_google_drive ... succeeded`
and `Gmail check complete`, no `runnable browser` / `Incorrect padding` / `Event loop is closed`
lines; `select count(*) from processed_emails` > 0; the 11 reset articles reach `COMPLETED`;
briefing #148 `Pipeline` count ≤ the period's failures.

## Decisions & learnings (living log)

<!-- Append a dated entry whenever reality contradicts the plan or a decision is made.
     A behavior change isn't done until it's reflected here. -->

- 2026-09-11: Sprint created.
- 2026-09-11: Root cause of the Gmail outage is a config/file mismatch, not code: the token was
  written plaintext by `scripts/authorize_gmail.py` on 2026-06-11 and `TOKEN_ENCRYPTION_KEY`
  arrived in `.env` on 2026-08-14. Nothing migrated the file, and the failure mode — a Fernet
  `InvalidToken` — was caught, logged, and turned into an interactive OAuth flow inside a
  Celery worker. "Emails: 0" in 28 briefings was this, indistinguishable from a quiet inbox.
- 2026-09-11: `think=False` was only honoured on the Ollama path. GLM 5.2 via OpenRouter spent
  the whole `max_tokens` budget reasoning and returned empty content with `finish_reason=length`,
  which `_call_openrouter` returned as `""` — an empty answer that looked like a short one.
- 2026-09-11: The plaintext-token migration re-saves through the existing save path, but the
  `app` container mounts `credentials/` read-only (compose line 58) while the worker mounts it
  read-write. A save failure there is logged and the credentials are still returned — otherwise
  the migration would turn a readable token into `None` in the API process, which is the exact
  shape being fixed. The worker's next load performs the migration.
- 2026-09-11: `authorize()` grew `interactive`/`port`/`open_browser` so the script and the
  service share one OAuth code path; before, the script had its own copy that wrote plaintext.
- 2026-09-11: Adversary review (NO-GO, then fixed): the router was closed at one of five
  construction sites, and the briefing task's own router — only built when there are emails,
  i.e. never in 28 days — would have started leaking the day Gmail came back. `ModelRouter` is
  now an async context manager and every site uses it (`articles`, `briefing`, `agent_task`,
  the API lifespan, `ingest_medium`). A rule each caller re-implements is a rule that disagrees
  with itself.
- 2026-09-11: Same review found `_parse_area` in the recategorizer returning `"innovation"` for
  an empty or unmatched response and the batch counting it as a success — the same empty-GLM
  failure, one function away, filed as a confident wrong answer. It now returns `None` and the
  batch counts a failure without calling `on_result`.
- 2026-09-11: The migration re-encrypts the token bytes as granted rather than saving the
  `Credentials` object, which would rewrite `scopes` to today's `SCOPES` list and make the file
  claim a Drive scope the June token may not have.
- 2026-09-11: Deployed (PR #12, `.28` on `main` b849793). Manual runs: token migrated to Fernet,
  `Gmail check complete: 0 new emails`, `sync_google_drive` created 35 / unchanged 38 / failed 0,
  `summarize_pending` 8/11 OK + 3 `empty article body`; 0 ERROR/Traceback lines since.
- 2026-09-11: Pulled `AlertService` wiring into scope after all. The four-week outage was only
  ever visible in a log nobody reads; `AlertService` was complete, tested and unused. The gate is
  one alert per task per day (Redis `SET NX EX`, so it holds across the worker's forked
  processes) rather than the service's in-memory 15-minute cooldown — the user wants one digest
  a day, not an hourly page, and per-process memory would have paged from each fork.
- 2026-09-11: Second adversary review (NO-GO, fixed): the alert text was sent as Telegram
  Markdown unescaped — the real Gmail error contains `authorize_gmail.py`, one unbalanced `_`,
  which Telegram rejects with a 400 that `_send` swallowed after the Redis gate had already
  claimed the day. `escape_telegram_markdown` already existed in `briefing.py`; it now lives in
  `telegram.py` and every `AlertService` message uses it, `_send` returns a delivery bool, and a
  failed delivery releases the gate. Also, `XAuthError` only covered a never-authorized bot; a
  revoked refresh token (`OAuth2Error`) and a 401/403 from the API — the realistic outage shapes
  — now raise it too, and an unreadable token file is no longer reported as an absent one.
- 2026-09-11: PR #13 merged and deployed on `.28` (30a99ce). Real-run probe from the worker
  with the genuine Gmail error text: `alert_auth_failure` → `True` (Telegram accepted the
  escaped message), immediate repeat → `False` (Redis day gate). Remaining criterion is
  briefing #148.
- 2026-09-11: Notion pulled in too. Its failure shape was worse than Gmail's: `sync_all` caught
  `HTTPStatusError` per database and counted a 401 as `failed: 1` inside `success: True`, and
  `ingest_bookmarks` isolated the same 401 per bookmark as "a bad bookmark, retry next cycle".
  A dead integration token would have produced a green task result every hour. `NotionAuthError`
  is raised before `raise_for_status` in both HTTP call sites and re-raised through both
  isolation layers.
- 2026-09-11: Third adversary review (NO-GO, fixed): Notion has three egress paths, not two.
  Page markdown goes through `notion2md` → `notion_client`, whose 401 is an `APIResponseError`,
  not an `httpx.HTTPStatusError`, and landed in `_sync_database`'s per-page `except Exception`
  as `failed: N` inside `success: True`. Worse, notion2md's client is a process-wide singleton
  pinned to the first token it saw, so after a key rotation without a worker restart the query
  path (new key) succeeds while every page export (old key) 401s — forever, green. Now
  translated to `NotionAuthError` and re-raised through the per-page isolation. The review also
  showed both `raise_for_notion_auth` call sites could be deleted with the suite staying green;
  each now has a wire-level test driving a real 401 through `httpx.MockTransport`. The bookmark
  task alerts X and Notion failures under separate day-gate keys.
- 2026-09-11: PR #14 merged and deployed on `.28` (fea589b); worker clean after restart.
- 2026-09-25: Chat replies capped at `CHAT_MAX_TOKENS=4096` and `/api/agent/query` maps a provider
  402 to 503 "LLM provider out of credit". Why: the kh routing canary read HTTP 500 on
  2026-09-23..25; the cause was OpenRouter 402 because each chat call reserved the provider default
  of 131072 output tokens, which fails at any balance under a few dollars even for a one-line
  reply, and the route flattened it into a generic 500 that named nothing. Telegram still replies
  with the generic `AGENT_ERROR_REPLY` on the same error (not changed).
- 2026-09-25: Adversary review of PR #15 (NO-GO) found the cap created a new silent success:
  pydantic-ai returns text cut off at `max_tokens` (`finish_reason='length'`) as ordinary output,
  so a half-answer was stored and returned as complete. Now marked with `TRUNCATION_NOTICE` in
  both reply and history, counted as `AGENT_ERRORS{error_type="truncated"}`. The cap is one
  constant, `budget.AGENT_MAX_TOKENS = 16384`, shared by the task agent, which had the same
  uncapped 402 exposure in Celery. 16384, not 4096, because glm-5.2 may spend part of the cap on
  reasoning; it still reserves an eighth of the default. The canary now prints the route's
  `detail`, since 503 also means "Database not available". UNVERIFIED: that OpenRouter's credit
  reservation follows `max_completion_tokens` — confirm from the first canary run after deploy.
