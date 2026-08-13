"""Prometheus metrics for AIOS.

Exposes counters and histograms for request latency, agent calls,
budget usage, and model routing.

Author: Leif Naess
"""

from prometheus_client import Counter, Histogram, Info

# Application info
APP_INFO = Info("aios", "AIOS application metadata")
APP_INFO.info({"version": "0.1.0"})

# HTTP request metrics
REQUEST_LATENCY = Histogram(
    "aios_http_request_duration_seconds",
    "HTTP request latency",
    labelnames=["method", "path", "status"],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
)

REQUEST_COUNT = Counter(
    "aios_http_requests_total",
    "Total HTTP requests",
    labelnames=["method", "path", "status"],
)

# Agent metrics
AGENT_CALLS = Counter(
    "aios_agent_calls_total",
    "Total agent invocations",
    labelnames=["agent", "model"],
)

AGENT_ERRORS = Counter(
    "aios_agent_errors_total",
    "Total agent errors",
    labelnames=["agent", "error_type"],
)

# Which tool the agent actually reached for. The KH routing canary used to infer
# this from Postgres index counters, which silently mis-reported a real search as
# a regression whenever the planner picked a different access path.
TOOL_CALLS = Counter(
    "aios_tool_calls_total",
    "Total agent tool invocations by tool name",
    labelnames=["tool"],
)

AGENT_LATENCY = Histogram(
    "aios_agent_duration_seconds",
    "Agent call duration",
    labelnames=["agent"],
    buckets=[0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0],
)

# Budget metrics
BUDGET_SPEND = Counter(
    "aios_budget_spend_usd",
    "Cumulative agent budget spend in USD",
    labelnames=["agent", "model"],
)

# Model routing metrics
ROUTING_DECISIONS = Counter(
    "aios_routing_decisions_total",
    "Model routing decisions",
    labelnames=["task_type", "provider", "model"],
)

ROUTING_FALLBACKS = Counter(
    "aios_routing_fallbacks_total",
    "Model routing fallbacks (Ollama → Claude)",
    labelnames=["task_type"],
)

# Gmail workflow metrics
GMAIL_CHECKS = Counter(
    "aios_gmail_checks_total",
    "Gmail check workflow runs",
    labelnames=["status"],
)

EMAILS_PROCESSED = Counter(
    "aios_emails_processed_total",
    "Emails fetched and summarized",
)

# Telegram metrics
TELEGRAM_MESSAGES = Counter(
    "aios_telegram_messages_total",
    "Telegram messages received",
    labelnames=["status"],
)
