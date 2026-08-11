#!/usr/bin/env bash
# Knowledge Hub ROUTING canary — does the agent actually call the search tool?
#
# The sibling canary (kh_canary.sql) proves the corpus, index and ranking are
# healthy. It cannot prove the agent USES them, and on 2026-08-11 that was the
# other half of the failure: asked to "search my personal knowledge hub", AIOS
# ran for 19 seconds, reported six searches, answered "nothing on this topic" —
# and queried the articles table ZERO times. Every retrieval fix in the world is
# inert if the agent never reaches for it.
#
# The assertion is deliberately NOT about the prose. It reads Postgres index
# counters either side of one real agent call and requires that a search
# actually happened. That is the method that exposed the original defect, and it
# is immune to a confident, well-formatted, entirely wrong answer.
#
# Costs one model call per run (~12-40s, cents). That is why it is a separate
# script from the free SQL canary rather than folded into it.
#
# Exit 0 = routed correctly. Exit 1 = did not search, with the reason on stdout.
#
# Author: Leif Naess
set -uo pipefail

AIOS_URL="${CANARY_AIOS_URL:-http://127.0.0.1:8000/api/agent/query}"
ENV_FILE="${CANARY_ENV_FILE:-/home/leif/projects/aios/.env}"
TIMEOUT="${CANARY_TIMEOUT:-120}"

# Phrased the way the cockpit's pass 1 phrases it — a natural knowledge-hub
# question, NOT "use the search_articles tool". Naming the tool would test that
# the agent can obey an instruction we already know it obeys, while the thing
# worth guarding is that a natural question still routes to the corpus.
# It approximates AIS-OS `_KH_ONLY_INSTRUCTIONS` rather than duplicating it; if
# that prompt changes materially, this should be revisited.
# Overridable so the failing path can actually be exercised: a question that
# needs no corpus must make this script exit 1. A canary whose alarm has never
# been shown to sound is an assumption, not a check.
QUESTION="${CANARY_QUESTION:-Search only my personal knowledge hub: what do I have on agentic AI in process industries? Do not search the web.}"

counters() {
  docker exec aios-postgres psql -U aios -d aios -qtA -c \
    "select coalesce(sum(idx_scan),0) from pg_stat_user_indexes
     where relname='articles' and indexrelname in ('ix_articles_search_tsv','ix_articles_primary_tag');" 2>/dev/null
}

key=$(grep '^AGENT_API_KEY=' "$ENV_FILE" 2>/dev/null | cut -d= -f2- | tr -d '"'"'"'')
if [ -z "$key" ]; then
  echo "AGENT_API_KEY not found in $ENV_FILE"
  exit 1
fi

before=$(counters)
case "$before" in ""|*[!0-9]*) echo "cannot read index counters (is aios-postgres up?)"; exit 1 ;; esac

body=$(python3 -c 'import json,sys; json.dump({"message": sys.argv[1]}, sys.stdout)' "$QUESTION")
http=$(curl -s -o /tmp/kh_routing_canary.out -w '%{http_code}' --max-time "$TIMEOUT" \
        -X POST "$AIOS_URL" -H "X-API-Key: $key" \
        -H 'Content-Type: application/json' -d "$body")
if [ "$http" != "200" ]; then
  echo "agent endpoint returned HTTP $http"
  exit 1
fi

after=$(counters)
case "$after" in ""|*[!0-9]*) echo "cannot read index counters after the call"; exit 1 ;; esac

delta=$(( after - before ))
if [ "$delta" -lt 1 ]; then
  # The exact 2026-08-11 signature: a 200, a fluent answer, and no search.
  echo "agent answered without searching the corpus (0 index scans) — routing has regressed"
  exit 1
fi

echo "${delta} corpus search(es)"
exit 0
