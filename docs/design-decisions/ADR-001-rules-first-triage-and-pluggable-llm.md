# ADR-001: Rules-First Triage and Pluggable LLM Adapter

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
Sending every test failure (stacktrace, network failures, DOM, console) straight to a hosted LLM is slow, expensive, non-deterministic in CI, and unnecessary when deterministic signals already prove the cause (e.g., HTTP 503 network failures, connection refused, or strict-mode selector ambiguity).

## Decision
1. Implement a **rules-first classifier** in the Failure Triage Agent that evaluates deterministic signals first and invokes an LLM only when signals are ambiguous.
2. Abstract all model calls behind a typed `LLMAdapter` protocol supporting three backends:
   - `mock` (default in CI: deterministic, \$0 cost, offline)
   - `anthropic` (Claude API)
   - `ollama` (local open-weight fallback)

## Consequences
- **Positive:** CI runs are free and reproducible; rules-only vs. rules+LLM vs. local Ollama vs. Claude can be benchmarked side-by-side in `make benchmark`.
- **Negative:** Deterministic rules must be maintained carefully to avoid false-confident classifications on nuanced backend/product defects.

## Alternatives Considered
- **LLM-only classification:** Rejected due to unnecessary cost, higher latency, and flaky CI behavior.
- **Hardcoded Anthropic dependency:** Rejected because it blocks offline/local contributors and free CI verification.
