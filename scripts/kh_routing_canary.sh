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
# NOTE: this checks that the corpus WAS searched, never that the web was not.
# In normal operation the knowledge-hub search builds the context for a live
# web search — web calls are the design, not a symptom. Do not make this pass
# by taking web_search away from the agent.
#
# Author: Leif Naess
set -uo pipefail

AIOS_URL="${CANARY_AIOS_URL:-http://127.0.0.1:8000/api/agent/query}"
ENV_FILE="${CANARY_ENV_FILE:-/home/leif/projects/aios/.env}"
TIMEOUT="${CANARY_TIMEOUT:-120}"
METRICS_URL="${CANARY_METRICS_URL:-http://127.0.0.1:8000/metrics}"

# The canary gets its OWN conversation thread. It used to post to 900001, the
# AIS-OS daemon's live thread, which is wrong in both directions: the canary
# wrote probe questions into production history, and it inherited whatever was
# already sitting there. On 2026-08-13 the second direction bit — a model outage
# had left 21 unanswered daemon questions in 900001, the agent read that backlog
# back and answered it instead of the question asked, and this script reported a
# routing regression that did not exist. An isolated thread makes the check
# depend only on the call it actually makes.
CHAT_ID="${CANARY_CHAT_ID:-900002}"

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

# Every index a genuine corpus search can land on. search_articles ranks with
# `search_tsv @@ q` and falls back to ILIKE over title/header/abstract1-3, so the
# planner may choose the fts, tsv, tag or any trgm index. The original pair
# (search_tsv, primary_tag) was too narrow: on 2026-08-13 a search that really
# ran was reported as "routing has regressed" because it took the fts path.
# Background ingest indexes (pkey, url_hash, download_status, synced_to_hub,
# summarize_status, slug, source*) are excluded on purpose — counting those
# would let ordinary celery traffic pass the check with no agent search at all.
SEARCH_INDEXES="'ix_articles_search_tsv','ix_articles_fts','ix_articles_primary_tag','ix_articles_trgm_title','ix_articles_trgm_header','ix_articles_trgm_abstract1','ix_articles_trgm_abstract2','ix_articles_trgm_abstract3'"

counters() {
  docker exec aios-postgres psql -U aios -d aios -qtA -c \
    "select coalesce(sum(idx_scan),0) from pg_stat_user_indexes
     where relname='articles' and indexrelname in ($SEARCH_INDEXES);" 2>/dev/null
}

# The assertion itself: did the agent CALL the corpus tool. Index counters were
# the original method and they proved unreliable in both directions — a real
# search took the fts path, then the ILIKE fallback, and neither moved the two
# indexes being watched, so a healthy agent was twice reported as regressed.
# aios_tool_calls_total is incremented inside the tool, so it cannot be produced
# by a fluent answer, and it does not care which access path the planner picks.
tool_calls() {
  curl -s --max-time 10 "$METRICS_URL" |
    awk -v t="$1" '$0 ~ "^aios_tool_calls_total\\{tool=\"" t "\"\\}" {print $2}' |
    tail -1
}

# Diagnostic only — a sequential scan means the corpus was read without any
# index, which is a performance problem worth seeing but is NOT counted as a pass:
# background jobs seq-scan articles too, so it cannot distinguish agent from cron.
seq_counter() {
  docker exec aios-postgres psql -U aios -d aios -qtA -c \
    "select coalesce(seq_scan,0) from pg_stat_user_tables where relname='articles';" 2>/dev/null
}

# The thread is reset before every run. Isolating the canary onto its own chat_id
# was only half the fix: the thread still accumulated, so run N read run N-1's
# answer to this very same question as history and could restate it instead of
# searching again. A canary whose result depends on whether it ran before is not
# a check, it is a coin flip. Hermetic per run is the point.
reset_thread() {
  docker exec aios-postgres psql -U aios -d aios -qtA -c \
    "delete from messages where chat_id=$CHAT_ID;" >/dev/null 2>&1
}

key=$(grep '^AGENT_API_KEY=' "$ENV_FILE" 2>/dev/null | cut -d= -f2- | tr -d '"'"'"'')
if [ -z "$key" ]; then
  echo "AGENT_API_KEY not found in $ENV_FILE"
  exit 1
fi

reset_thread

before=$(counters)
seq_before=$(seq_counter)
case "$before" in ""|*[!0-9]*) echo "cannot read index counters (is aios-postgres up?)"; exit 1 ;; esac

search_before=$(tool_calls search_articles); search_before=${search_before:-0}
context_before=$(tool_calls read_context);   context_before=${context_before:-0}
web_before=$(tool_calls search_web);         web_before=${web_before:-0}

body=$(python3 -c 'import json,sys; json.dump({"message": sys.argv[1], "chat_id": int(sys.argv[2])}, sys.stdout)' "$QUESTION" "$CHAT_ID")
http=$(curl -s -o /tmp/kh_routing_canary.out -w '%{http_code}' --max-time "$TIMEOUT" \
        -X POST "$AIOS_URL" -H "X-API-Key: $key" \
        -H 'Content-Type: application/json' -d "$body")
if [ "$http" != "200" ]; then
  # The route's `detail` names the cause -- a 503 is both "LLM provider out of
  # credit" and "Database not available", and the status alone cannot tell them
  # apart. Falls back to the raw body when it is not JSON.
  detail=$(python3 -c 'import json,sys
raw=open(sys.argv[1]).read()
try: print(json.loads(raw).get("detail", raw)[:120])
except Exception: print(raw[:120])' /tmp/kh_routing_canary.out 2>/dev/null)
  echo "agent endpoint returned HTTP $http${detail:+: $detail}"
  exit 1
fi

after=$(counters)
case "$after" in ""|*[!0-9]*) echo "cannot read index counters after the call"; exit 1 ;; esac

delta=$(( after - before ))
seq_after=$(seq_counter)
seq_delta=$(( ${seq_after:-0} - ${seq_before:-0} ))

search_after=$(tool_calls search_articles); search_after=${search_after:-0}
context_after=$(tool_calls read_context);   context_after=${context_after:-0}
web_after=$(tool_calls search_web);         web_after=${web_after:-0}

# awk, because the counters come back as Prometheus floats ("3.0").
searched=$(awk -v a="$search_after" -v b="$search_before" 'BEGIN{printf "%d", a-b}')
ctx_used=$(awk -v a="$context_after" -v b="$context_before" 'BEGIN{printf "%d", a-b}')
web_used=$(awk -v a="$web_after" -v b="$web_before" 'BEGIN{printf "%d", a-b}')

if [ "$searched" -lt 1 ]; then
  # The 2026-08-11 signature: a 200, a fluent answer, and no corpus search.
  # Naming where it went instead turns "it regressed" into a lead.
  echo "agent answered without calling search_articles — routing has regressed"
  echo "  went instead to: read_context=${ctx_used} search_web=${web_used}"
  echo "  (articles index scans ${delta}, sequential ${seq_delta})"
  exit 1
fi

echo "${searched} corpus search(es) [read_context=${ctx_used} search_web=${web_used}, index scans ${delta}]"
exit 0
