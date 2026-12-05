# ADR-005: Untrusted DOM Prompt-Injection Defense and Redaction

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
Because HealTriage-QA inspects raw DOM trees, console logs, and network failure records from the application under test, an attacker (or third-party script) could plant prompt-injection text inside page content or expose credentials/PII in captured artifacts.

## Decision
1. Treat all captured page artifacts as **untrusted data**.
2. Run a deterministic sanitizer + regex PII/secret redactor (`PIIRedactor`) before persisting LLM-bound payloads or calling any LLM adapter.
3. Wrap sanitized DOM snippets in explicit data-only delimiters, restrict LLMs to strict Pydantic v2 JSON outputs, and **forbid tool-calling** from LLM responses inside triage/healing prompts.

## Consequences
- **Positive:** Prevents instruction hijacking from page content and prevents accidental leakage of tokens/passwords into external LLM logs.
- **Negative:** Aggressive redaction patterns may mask legitimate test text if misconfigured; mitigated by configuring app-specific patterns in `apps/*.yaml`.

## Alternatives Considered
- **Sending raw outerHTML directly to the LLM:** Rejected due to prompt-injection exposure, token bloat, and PII risk.
