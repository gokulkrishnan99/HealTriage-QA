# ADR-009: Observability (Prometheus, Grafana, OpenTelemetry) & Kafka Event Evidence Plugin

- **Status:** Accepted (Phase 5)
- **Date:** 2026-12-01
- **Context:** HealTriage-QA persists benchmark runs, past failures, `ExplainabilityRecord`s, and pending human-review test debt in local SQLite stores (`data/benchmarks.db`, `data/healtriage.db`). Operators and reviewers need (1) live metrics dashboards, (2) distributed/nested trace visibility into agent routing and the 6-point validation gate, (3) an offline XSS-safe HTML audit view of every AI decision, and (4) a non-blocking async event correlation backend for `order.confirmed` in microservices workflows.

## Decisions

1. **Pull-Based FastAPI `/metrics` Without Pushgateway:**
   - A lightweight FastAPI service (`src/healtriage/api/app.py`) reads directly from local SQLite stores on scrape and renders Prometheus text format via a per-scrape `CollectorRegistry` (`src/healtriage/observability/metrics.py`).
   - Why: Avoids Pushgateway statefulness, stale pushed metrics, and extra infrastructure complexity while guaranteeing zero unrequested services.
   - Label hygiene: `sanitize_metric_label` restricts every metric label to bounded low-cardinality tokens so selectors, URLs, stacktraces, and PII can never cause Prometheus cardinality explosions or secret leaks.

2. **Provisioned Grafana Dashboards as Code:**
   - `docker/prometheus/prometheus.yml` scrapes `healtriage-api:8000/metrics`.
   - `dashboards/provisioning/` and `dashboards/healtriage-overview.json` load automatically with Prometheus preconfigured; every metric queried in the dashboard is unit-tested against live `/metrics` output so panels never drift from exported metric names.

3. **OpenTelemetry Traces With Zero-Dependency Local JSONL Default:**
   - `configure_tracing()` (`src/healtriage/observability/tracing.py`) defaults to `JSONLSpanExporter` writing `data/traces.jsonl` cleanly offline without any tracing backend container.
   - An OTLP HTTP exporter is enabled **only** when `OTEL_EXPORTER_OTLP_ENDPOINT` is explicitly set.
   - Spans instrument `FailureTriageAgent.triage`, `LocatorHealingAgent.heal`, and `LocatorValidationGate.validate` (including individual child spans `healtriage.gate.<check_name>` for all 6 deterministic checks).

4. **XSS-Safe Static Explainability HTML Report:**
   - `src/healtriage/reporting/explainability_html.py` passes all untrusted fields (rationale, DOM snippets, evidence, gate rejection details) through `PIIRedactor.redact_text()` AND `html.escape(..., quote=True)` inside a standalone CSP-protected HTML document (`default-src 'none'; style-src 'unsafe-inline'`).

5. **Kafka/Redpanda Event Evidence Behind Existing `EventEvidenceProvider`:**
   - `KafkaEventEvidenceProvider` (`src/healtriage/agents/kafka_plugin.py`) implements the Phase 3 `EventEvidenceProvider` protocol cleanly with two modes: live `confluent_kafka.Consumer` polling (`is_simulated=False`) when `bootstrap_servers` is configured, and deterministic **replayed Kafka envelopes** (`kafka_envelope_replay`, `is_simulated=True`) for CI/offline testing.
   - Redpanda + `order-event-demo` live under the optional Docker Compose `profiles: ["kafka"]` so default `docker compose up` remains lightweight.

## Consequences

- **Positive:** CI stays 100% free and offline while exposing standard Prometheus, Grafana, OpenTelemetry, and Kafka integration paths.
- **Limitation / Operational Note:** On machines without Docker installed, Compose/Prometheus/Grafana/Redpanda configurations are statically validated in unit tests and explicitly marked **`NOT RUNTIME-VERIFIED`** in `README.md`. The `triage-kafka` benchmark slice runs exclusively on **replayed Kafka envelopes**, not live broker events, with `9/10` cases resolved deterministically by rules (`8/8` event rules + `1` locator rule) and `1/10` routed to the Mock LLM.
