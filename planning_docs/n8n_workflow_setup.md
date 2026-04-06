# n8n → AIOS Integration Setup

## Network Connectivity (verified 2026-04-06)

| Direction | URL | Status |
|-----------|-----|--------|
| AIOS → n8n | `http://192.0.2.30:5678/healthz` | OK |
| n8n → AIOS | `http://192.0.2.28/health` (via Caddy) | OK |

- AIOS: 192.0.2.28, Caddy on port 80 (HTTP, LAN), Docker containers
- n8n: 192.0.2.30:5678, Docker, n8n-selfhoster stack
- AIOS `.env`: `N8N_BASE_URL=http://192.0.2.30:5678`, `N8N_WEBHOOK_SECRET` set

## AIOS Webhook Endpoint

**URL:** `http://192.0.2.28/webhooks/n8n`
**Method:** POST
**Auth:** HMAC-SHA256 signature in `X-Signature` header

### Payload format

```json
{
  "type": "ingest",
  "urls": ["https://example.com/article-1", "https://example.com/article-2"]
}
```

Only `type: "ingest"` with URL lists is accepted. Raw content payloads are rejected
(security: prevents prompt injection through the article pipeline).

### HMAC signature computation

The `X-Signature` header must contain `sha256=HMAC-SHA256(request_body, secret)`.

The secret is the value of `N8N_WEBHOOK_SECRET` from AIOS `.env`.

---

## First Workflow: RSS → AIOS Article Ingest

This workflow watches RSS feeds and sends new article URLs to AIOS for ingestion
into the article pipeline (download → summarize → sync to context hub).

### n8n Workflow Nodes

```
[Schedule Trigger] → [RSS Feed Read] → [Code: Build Payload + HMAC] → [HTTP Request: POST to AIOS]
```

#### Node 1: Schedule Trigger
- **Type:** Schedule Trigger
- **Interval:** Every 6 hours

#### Node 2: RSS Feed Read
- **Type:** RSS Feed Read
- **URL:** One or more RSS feed URLs (configure per feed, or use multiple nodes)
- Example feeds:
  - `https://simonwillison.net/atom/everything/`
  - `https://blog.pragmaticengineer.com/rss/`
  - `https://martinfowler.com/feed.atom`

#### Node 3: Code (Build Payload + HMAC)
- **Type:** Code
- **Language:** JavaScript
- **Code:**

```javascript
const crypto = require('crypto');

// Collect URLs from RSS items
const urls = $input.all().map(item => item.json.link).filter(Boolean);

if (urls.length === 0) {
  return [];
}

const payload = JSON.stringify({
  type: "ingest",
  urls: urls
});

// Compute HMAC-SHA256 — secret must match N8N_WEBHOOK_SECRET in AIOS .env
const secret = "YOUR_N8N_WEBHOOK_SECRET_HERE";
const signature = "sha256=" + crypto.createHmac("sha256", secret)
  .update(payload)
  .digest("hex");

return [{
  json: {
    payload: payload,
    signature: signature
  }
}];
```

**Important:** Replace `YOUR_N8N_WEBHOOK_SECRET_HERE` with the actual value from
AIOS `.env` (`N8N_WEBHOOK_SECRET`). In n8n, store this as a credential or
environment variable rather than hardcoding.

#### Node 4: HTTP Request
- **Type:** HTTP Request
- **Method:** POST
- **URL:** `http://192.0.2.28/webhooks/n8n`
- **Body Content Type:** JSON
- **Specify Body:** Using Fields Below
  - Send raw body: `{{ $json.payload }}`
- **Headers:**
  - `X-Signature`: `{{ $json.signature }}`
  - `Content-Type`: `application/json`

Alternatively, set **Body Content Type** to "Raw" and use `{{ $json.payload }}` as the
raw body, with the header `Content-Type: application/json`.

### Expected Response

```json
{
  "status": "accepted",
  "registered": 3,
  "duplicates": 1
}
```

- `registered`: New URLs queued for download
- `duplicates`: URLs already in the database (deduped by URL hash)

### What happens after ingest

AIOS Celery Beat handles the rest automatically:
1. `articles-download` (hourly) — downloads the article content
2. `articles-summarize` (every 30 min) — generates header + abstract via Ollama
3. `articles-sync-hub` (hourly) — publishes summary cards to context hub

---

## Future Workflows (not yet built)

| Workflow | Trigger | Action |
|----------|---------|--------|
| Newsletter → AIOS | n8n Email Trigger / IMAP | Extract article URLs → POST to AIOS webhook |
| Twitter/X bookmarks → AIOS | n8n Schedule + scraper | Extract URLs → POST to AIOS webhook |
| Readwise highlights → AIOS | n8n Readwise API | Extract URLs → POST to AIOS webhook |
| AIOS → n8n (agent-triggered) | AIOS agent tool `run_n8n_workflow()` | Agent triggers n8n workflow for external actions |

All follow the same pattern: extract URLs, compute HMAC, POST to `/webhooks/n8n`.
