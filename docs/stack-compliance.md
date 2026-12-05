# Stack Compliance Audit

This document classifies every dependency in `pyproject.toml` and every external/infra technology documented in the repository into **`used`**, **`optional`**, **`config-only`**, or **`not used`**, with exact proving files at `v0.1.0`.

## Summary Ledger

| Technology / Library | Classification | Proving Files & Runtime Status |
| :--- | :--- | :--- |
| **LangGraph (`langgraph` / `StateGraph`)** | **not used** | Declared in `pyproject.toml:21`; **0 imports** in `src/`, `tests/`, `benchmarks/` and **0 `StateGraph` builders**. `src/sentinel/orchestrator/__init__.py` has no executable code. Agents run via direct Python classes, CLI (`src/sentinel/cli.py`), and benchmark runners. |
| **Claude Agent SDK** | **not used** | **0 dependencies** and **0 imports** anywhere; `src/sentinel/llm/anthropic_adapter.py` uses the direct `anthropic` Python SDK instead. |
| **PostgreSQL (`psycopg`)** | **not used** | Declared as an optional extra in `pyproject.toml:31-35`; **0 imports** in `src/`, `tests/`, `benchmarks/`. All runtime persistence uses `sqlite3`. |
| **HAR Archive Capture** | **not used** | `FailureArtifactBundle` (`src/sentinel/engine/artifacts.py`) captures console errors and HTTP >= 400 `NetworkFailureRecord` objects via Playwright event listeners, not `.har` archive exports. (Only `PageReplayManager` in `src/sentinel/engine/replay.py` supports optional Playwright `route_from_har` replay.) |
| **`pre-commit`** | **config-only** | Configured in `.pre-commit-config.yaml` and `pyproject.toml:53` (existence asserted in `tests/unit/test_scaffold.py:274`). Hooks were not installed or executed locally; formatting/lint/typecheck run via `.\scripts\tasks.ps1`. |
| **`uvicorn`** | **config-only** | Referenced as ASGI command in `docker-compose.yml` (`pyproject.toml:20`); **0 Python imports** in `src/` or `tests/` (`FastAPI` endpoints are unit-tested via `starlette`/`fastapi.testclient`). |
| **Docker Compose / Prometheus / Grafana / Redpanda** | **config-only** | Provisioned in `docker-compose.yml`, `dashboards/sentinel-overview.json`, and Prometheus config; statically validated in `tests/unit/test_observability.py`, **`NOT RUNTIME-VERIFIED`** locally (Docker Desktop absent). |
| **GitHub Actions CI & `weekly-report.yml`** | **config-only** | Defined in `.github/workflows/ci.yml` and `.github/workflows/weekly-report.yml`; statically validated in `tests/unit/test_scaffold.py` and **`NOT RUN ON GITHUB`**. |
| **`sentence-transformers`** | **optional** | Optional Poetry group `embeddings` (`pyproject.toml:43-47`), lazy-imported in `src/sentinel/knowledge/embeddings.py:99`, unit-tested only for its missing-package `RuntimeError` (`tests/unit/test_knowledge.py:54-62`). Default runs use `HashEmbedder`. |
| **Ollama (`OllamaLLMAdapter`)** | **optional** | Implemented in `src/sentinel/llm/ollama_adapter.py`, wired in `src/sentinel/llm/factory.py:38-42` and `src/sentinel/config.py:59-60`, factory-tested in `tests/unit/test_mock_llm.py:140-144`; never executed against a live Ollama server (`not yet measured`). |
| **Anthropic Claude (`AnthropicLLMAdapter`)** | **optional** | Implemented with `SENTINEL_MAX_COST_USD` cap & `verify_model()` in `src/sentinel/llm/anthropic_adapter.py`; unit-tested with mocked responses in `tests/unit/test_real_model_controls.py`, never executed against live Anthropic API locally (`not yet measured`). |
| **`confluent-kafka`** | **optional** | Optional extra (`pyproject.toml:32,36`), lazy-imported inside `KafkaEventEvidenceProvider` (`src/sentinel/agents/kafka_plugin.py:191`); benchmarked via offline replayed JSON envelopes (`triage_kafka_*`), live broker `NOT RUNTIME-VERIFIED`. |
| **`opentelemetry-exporter-otlp`** | **optional** | Lazy-imported inside `src/sentinel/observability/tracing.py:89` only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set; default runs use `JSONLSpanExporter` (`data/traces.jsonl`). |
| **`faiss-cpu`** | **optional** | Declared in `pyproject.toml:30` and wrapped in `FaissFlatIPIndex` (`src/sentinel/knowledge/store.py`), with transparent runtime fallback to `NumpyFlatIPIndex`. Locally `_swigfaiss.pyd` was initially blocked by Windows Application Control and when later loaded in `tests/unit/test_knowledge.py:199` exposed equal-score tie-break order `[2, 0]` vs. NumPy `[0, 2]`. |
| **`pydantic`, `pyyaml`, `structlog`, `sqlite3`, `numpy`** | **used** | Imported and executed across core contracts, configs, logging, persistence, and vector similarity (`src/sentinel/`, unit tests, benchmarks). |
| **`playwright`, `pytest`, `allure-pytest`, `pytest-cov`** | **used** | Imported and executed across browser POMs, 6-point validation gate, 31 E2E tests, and >=80% branch-covered unit suite. |
| **`fastapi`, `httpx`, `mcp`, `prometheus-client`, `opentelemetry-api`/`sdk`** | **used** | Imported and executed across `/metrics` API tests, `RestGitHubPRClient` dry-run/HTTP client module, stdio `sentinel-mcp` & `sentinel ask`, and local OTel span recording. |
| **`ruff`, `mypy` (`1.18.2` local)** | **used** | Executed cleanly via `.\scripts\tasks.ps1 lint` (`115` files) and `.\scripts\tasks.ps1 typecheck` (`56` source files, `mypy 1.20.2` not verified locally). |
