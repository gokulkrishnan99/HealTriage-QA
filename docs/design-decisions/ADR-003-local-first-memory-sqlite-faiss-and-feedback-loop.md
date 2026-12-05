# ADR-003: Local-First Memory (SQLite + FAISS) and Human Feedback Loop

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
Failure triage and locator healing improve significantly when the system recalls past failures, previously validated locator fingerprints, and whether engineers accepted or rejected earlier AI suggestions. However, requiring an external vector database or managed cloud store violates our zero-paid-cloud, 2-minute local demo goal.

## Decision
1. Store structured run metadata, `ExplainabilityRecord` payloads, learned file-to-test mappings, and human review decisions in **SQLite** (`psycopg` / PostgreSQL is not implemented in `v0.1.0`).
2. Store dense vector embeddings (default `HashEmbedder`, optional `sentence-transformers`) inside **FAISS** or pure-**NumPy** (`NumpyFlatIPIndex`) indexes persisted on disk.
3. Feed human accept/reject labels back into threshold calibration so abstention thresholds adapt to empirical precision.

## Consequences
- **Positive:** Zero external database setup; works offline in Docker and GitHub Actions; low memory footprint.
- **Negative:** Single-writer SQLite + local vector index files are not suited for concurrent multi-runner writes without implementing a multi-writer database backend (not built in `v0.1.0`).

## Alternatives Considered
- **ChromaDB / managed vector DBs:** Rejected per fixed tech-stack constraints and operational simplicity.
