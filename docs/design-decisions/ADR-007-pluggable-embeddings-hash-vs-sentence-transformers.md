# ADR-007: Pluggable Embeddings (HashEmbedder vs. SentenceTransformers)

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
HealTriage-QA uses FAISS for retrieving similar past failures (Phase 3), candidate locator fingerprints (Phase 4), and test-generation deduplication (Phase 7). Installing `sentence-transformers` pulls in PyTorch (~2 GB) and downloads HuggingFace model weights on first run, which slows CI, breaks offline environments, and makes unit tests non-deterministic if network access is restricted.

## Decision
1. Define an `EmbeddingBackend` protocol (`src/healtriage/knowledge/embeddings.py`) requiring only `dimension`, `model_name`, and `embed(texts) -> float32[N, dim]`.
2. Ship `HashEmbedder` as the default zero-network backend (`256`-dim signed SHA-256 word + char 3-gram feature hashing, L2-normalized) for CI, unit tests, and offline demos.
3. Keep `SentenceTransformerEmbedder` as an optional production backend under `[tool.poetry.group.embeddings]` (`poetry install --with embeddings`), lazy-imported so CI never downloads models or PyTorch.
4. Keep `faiss-cpu` and `numpy` in core dependencies so real FAISS vector indexing (`IndexFlatIP`) is exercised in every CI run.

## Consequences
- **Positive:** CI runs real SQLite + FAISS vector retrieval in milliseconds with zero network downloads and full determinism.
- **Negative:** Feature hashing relies on lexical/subword overlap rather than deep semantic synonyms; teams wanting synonym recall enable `SentenceTransformerEmbedder` in local/nightly environments.

## Alternatives Considered
- **Requiring `sentence-transformers` everywhere:** Rejected due to multi-GB PyTorch CI bloat and offline model-download failures.
- **Stubbing out FAISS with pure-Python loops:** Rejected because CI should exercise real FAISS index persistence and search.
