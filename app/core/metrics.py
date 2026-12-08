from __future__ import annotations

from prometheus_client import Counter, Histogram, generate_latest

HTTP_REQUESTS = Counter(
    "ticketpilot_http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "ticketpilot_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 8, 15, 30),
)
CHAT_REQUESTS = Counter("ticketpilot_chat_requests_total", "Chat requests", ["channel", "outcome"])
CHAT_LATENCY = Histogram(
    "ticketpilot_chat_latency_seconds",
    "End-to-end chat latency",
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 15, 30),
)
TOOL_CALLS = Counter(
    "ticketpilot_tool_calls_total", "Tool calls", ["tool", "side_effect", "outcome"]
)
LLM_TOKENS = Counter("ticketpilot_llm_tokens_total", "LLM tokens", ["direction"])
INGESTION_JOBS = Counter("ticketpilot_ingestion_jobs_total", "Ingestion jobs", ["status"])


def render_metrics() -> bytes:
    return generate_latest()
