# ADR-004: Chaos DOM Mutator and Reproducible Fault-Injection Benchmarks

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
Portfolio claims around AI self-healing and failure triage are often anecdotal ("it healed a button once"). Without a controlled fault-injection harness, it is impossible to measure false-heal rate, abstention rate, or classification F1 across releases.

## Decision
1. Build a **Chaos DOM Mutator** using Playwright `page.route` HTML response interception to deterministically inject all 7 mutation types:
   `id_rename`, `class_change`, `attribute_removal`, `text_change`, `element_moved`, `wrapper_added`, and `tag_replaced`.
2. Build `/benchmarks` early (Phase 2) with >= 100 locator breakages and >= 40 labeled multi-category failures (including simulated backend 5xx/timeouts and prompt-injection cases).
3. Auto-generate the README benchmark comparison table via `make benchmark` (`no-AI retry`, `rules-only`, `rules+LLM`, `Ollama`, `Claude`).

## Consequences
- **Positive:** Every accuracy, latency, and cost claim in the README is backed by a repeatable script and confusion matrix.
- **Negative:** Requires disciplined separation between rule/prompt tuning fixtures and held-out benchmark cases.

## Alternatives Considered
- **Manual ad-hoc demos against live site changes:** Rejected because live third-party apps rarely break deterministically on demand.
