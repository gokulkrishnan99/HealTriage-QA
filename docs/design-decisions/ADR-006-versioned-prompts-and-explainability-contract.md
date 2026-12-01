# ADR-006: Versioned Prompts and First-Class Explainability Contract

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
Prompt tweaks frequently cause silent regressions in triage accuracy or healing rationale, and engineers distrust AI decisions when they cannot see which evidence, model, prompt version, and cost produced a recommendation.

## Decision
1. Store all LLM prompt templates as versioned files under `prompts/` paired with golden-set regression tests.
2. Require every agent output (`TriageResult`, `HealDecision`, `RiskSelectionResult`, `GeneratedTestReview`) to embed an `ExplainabilityRecord` capturing `decision`, `why`, `evidence`, `confidence`, `validation_results`, `recommendation`, `model`, `prompt_version`, `tokens_in`, `tokens_out`, `cost_usd`, and `latency_ms`.

## Consequences
- **Positive:** Full auditability across Grafana, HTML reports, and MCP queries; prompt changes are regression-tested like code.
- **Negative:** Slightly larger payload per decision; negligible compared to test artifact sizes.

## Alternatives Considered
- **Inline f-string prompts and free-text logs:** Rejected because they hinder prompt A/B comparisons and automated cost/quality observability.
