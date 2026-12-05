# Release Checklist (Pre-Push & Post-v0.1.0 Verification)

GitHub Actions CI uses `pip install -e ".[mcp,dev]"` so publishing does **not** require regenerating `poetry.lock`. Complete any remaining optional or external runtime verifications below in a Linux/Docker/CI environment:

## Pre-Publish & First-Run Checks
- [ ] **1. Optional — Regenerate `poetry.lock` (`optional`):**
  - CI runs `pip install -e ".[mcp,dev]"` directly from `pyproject.toml`, so updating `poetry.lock` is **optional**. If you also want `poetry install --extras mcp` to work on Linux/macOS, run `poetry lock` on a host where `poetry` runs without Application Control blocks and commit `poetry.lock`.
- [ ] **2. Verify GitHub Actions CI (`ci.yml`, currently `NOT RUN ON GITHUB`):**
  - Push `master` and verify the `quality` job turns green on `ubuntu-latest` (lint, strict `mypy 1.20.2`, unit suite with NumPy default backend, and offline replay/simulated mock benchmarks).
  - Optionally trigger `e2e` manually (`workflow_dispatch`, non-blocking `continue-on-error: true`) and `.github/workflows/weekly-report.yml`.
  - Remove `"NOT RUN ON GITHUB"` qualifiers in `README.md` only after observing a green Actions run.
- [ ] **3. Optional — Docker Compose, Prometheus, Grafana & Redpanda (`NOT RUNTIME-VERIFIED`):**
  - Run `docker compose up -d` (and `docker compose --profile kafka up -d`) on a host with Docker Desktop/Engine.
  - Verify Prometheus scrapes `/metrics`, Redpanda flows `order-event-demo`, and all 13 panels populate in Grafana. Capture a real screenshot and replace the placeholder in `README.md`.
- [ ] **4. Optional — Claude Desktop / Claude Code Live MCP Interop (`client interop NOT VERIFIED`):**
  - Configure `healtriage-mcp` using `docs/mcp-client-setup.md` and test `ask_the_run`, `triage_failure`, and read-only `heal_locator`.
- [ ] **5. Optional Future Work — Real-Model Runs (`not yet measured`):**
  - Add `ANTHROPIC_API_KEY` locally in `.env` (or run Ollama locally) and run `python -m benchmarks.run --real-model` (`HEALTRIAGE_MAX_COST_USD=5.00`). Replace `not yet measured` rows strictly with observed real outputs.
- [ ] **6. Set Owner Config & Create GitHub Repository:**
  - Confirm `[tool.healtriage]` (`github_owner` / `repo_name`) in `pyproject.toml` and follow [docs/PUBLISH-GUIDE.md](PUBLISH-GUIDE.md) step-by-step.
