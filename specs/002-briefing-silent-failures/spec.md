# Sprint 002 — Briefing Silent Failures

Status: active   Updated: 2026-09-11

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

## Scope / non-goals

- In: `services/gmail.py`, `services/x_provider.py`, `services/model_router.py`,
  `services/briefing.py`, `worker/tasks/{gmail,articles}.py`, `scripts/authorize_gmail.py`.
- Out: wiring `AlertService` (unused today) to task failures; the nine April Medium download
  failures (real, old, left as they are); moving `.28` from `ci/one-gate-command` to `main`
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
- [ ] PR, merge, deploy on `.28`, reset the 11 articles, verify next runs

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
