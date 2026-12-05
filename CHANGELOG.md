# Changelog

All notable changes to HealTriage-QA are documented in this file.

## [v0.1.0] - 2026-12-03

### Added
- **Core Contracts & Safety Gates (`src/healtriage/models.py`, `src/healtriage/validation/`):** Pydantic v2 `ExplainabilityRecord`, `ValidationGateResult`, `DOMSanitizer`, `PIIRedactor`, AST safety validator, stripped-env subprocess sandbox, and 6-point Playwright `LocatorValidationGate`.
- **Target Profile & Chaos Fault Injection (`apps/saucedemo.yaml`, `src/healtriage/engine/`):** SauceDemo POM suite (`31` E2E tests), offline snapshot fixtures, 7 DOM mutation classes, and DOM-level buggy builds.
- **Failure Triage Agent (`src/healtriage/agents/triage.py`, `kafka_plugin.py`):** Rules-first classifier + SQLite/vector recall + opt-in LLM fallback + `KafkaEventEvidenceProvider` for replayed envelopes.
- **Locator Healing Agent (`src/healtriage/agents/healing.py`):** Structural fingerprinting, embeddings, LLM rerank, 6-point validation gate, unified git-diff patches, and paired live-vs-replay / hard-decoy evaluation slices.
- **Observability & Reporting (`src/healtriage/api/`, `src/healtriage/observability/`, `src/healtriage/reporting/`):** FastAPI `/metrics`, Prometheus & Grafana provisioning (`NOT RUNTIME-VERIFIED` locally), JSONL/OTLP tracing, XSS-safe static explainability HTML, and Markdown/HTML weekly quality reports.
- **Risk-Based Test Selection (`src/healtriage/agents/risk_selection.py`, `src/healtriage/cli.py`):** `healtriage select` CLI + `64`-commit original and distribution-shift simulated benchmarks (`is_simulated=True`).
- **Test Generation, Code Review & PR Automation (`src/healtriage/agents/test_generation.py`, `code_review.py`, `src/healtriage/automation/`):** Prompt-injection-hardened story intake, DOM-level mutant-kill verification, deterministic 6-rule AST/regex review, and `DryRunGitHubPRClient` / `RestGitHubPRClient` (`NOT RUN ON GITHUB`).
- **MCP Server, Ask-the-Run CLI & Feedback Loop (`src/healtriage/mcp/`, `src/healtriage/agents/feedback.py`):** Stdio `healtriage-mcp` server, `healtriage ask` grounded Q&A CLI (`32` template-matched + `16` blind paraphrased questions), simulated feedback loop (`no_change` threshold guard + gated stale memory checks), and `HEALTRIAGE_MAX_COST_USD` real-model safety runner.
- **Optional NumPy Vector Backend (`src/healtriage/knowledge/store.py`):** Pure-NumPy flat inner-product index fallback when `faiss` shared libraries are unavailable or blocked by Windows Application Control.

### Known Non-Verified Items at v0.1.0
- Docker Compose, Prometheus, Grafana, and Redpanda containers (`NOT RUNTIME-VERIFIED` locally).
- GitHub Actions CI (`ci.yml`, `weekly-report.yml`) and live `RestGitHubPRClient` (`NOT RUN ON GITHUB`).
- Live Anthropic Claude and local Ollama model runs (`not yet measured`; `ANTHROPIC_API_KEY` absent / Ollama absent locally).
- `mypy 1.20.2`, Linux FAISS parity, `poetry lock` update for optional `mcp` extra, and Claude Desktop / Claude Code MCP client interop.
