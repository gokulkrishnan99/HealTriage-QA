# ADR-003: Local-First Memory (SQLite + FAISS) and Human Feedback Loop

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
Failure triage and locator healing improve significantly when the system recalls past failures, previously validated locator fingerprints, and whether engineers accepted or rejected earlier AI suggestions. However, requiring an external vector database or managed cloud store violates our zero-paid-cloud, 2-minute local demo goal.

## Decision
1. Store structured run metadata, `ExplainabilityRecord` payloads, learned file-to-test mappings, and human review decisions in **SQLite** by default (with optional Postgres via `SENTINEL_STORAGE_URL`).
2. Store dense vector embeddings generated locally by `sentence-transformers` inside **FAISS** indexes persisted on disk.
3. Feed human accept/reject labels back into threshold calibration so abstention thresholds adapt to empirical precision.

## Consequences
- **Positive:** Zero external database setup; works offline in Docker and GitHub Actions; low memory footprint.
- **Negative:** Single-writer SQLite + local FAISS files are not suited for concurrent multi-runner writes without switching to the Postgres backend.

## Alternatives Considered
- **ChromaDB / managed vector DBs:** Rejected per fixed tech-stack constraints and operational simplicity.
