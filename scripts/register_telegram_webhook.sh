#!/usr/bin/env bash
# register_telegram_webhook.sh — Register the Telegram webhook URL.
#
# Usage:
#   bash scripts/register_telegram_webhook.sh https://justresults.no
#   bash scripts/register_telegram_webhook.sh https://aios.tail12345.ts.net
#
# Requires TELEGRAM_BOT_TOKEN and WEBHOOK_SECRET in .env.
#
# Author: Leif Naess

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "$PROJECT_DIR/.env" ]; then
    set -a
    # shellcheck source=/dev/null
    source "$PROJECT_DIR/.env"
    set +a
fi

BASE_URL="${1:-}"

if [ -z "$BASE_URL" ]; then
    echo "Usage: bash scripts/register_telegram_webhook.sh <BASE_URL>"
    echo "  Example: bash scripts/register_telegram_webhook.sh https://justresults.no"
    exit 1
fi

if [ -z "${TELEGRAM_BOT_TOKEN:-}" ]; then
    echo "ERROR: TELEGRAM_BOT_TOKEN not set in .env"
    exit 1
fi

if [ -z "${WEBHOOK_SECRET:-}" ]; then
    echo "ERROR: WEBHOOK_SECRET not set in .env"
    exit 1
fi

WEBHOOK_URL="${BASE_URL}/telegram/webhook"

echo "Registering Telegram webhook..."
echo "  URL: $WEBHOOK_URL"
echo "  Secret: (set)"
echo

RESPONSE=$(curl -s -X POST \
    "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/setWebhook" \
    -H "Content-Type: application/json" \
    -d "{
        \"url\": \"${WEBHOOK_URL}\",
        \"secret_token\": \"${WEBHOOK_SECRET}\",
        \"allowed_updates\": [\"message\"]
    }")

echo "Response: $RESPONSE"

# Verify
echo
echo "Verifying webhook info..."
curl -s "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getWebhookInfo" | python3 -m json.tool
