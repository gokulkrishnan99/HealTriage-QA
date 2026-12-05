# Release Checklist (Pre-Push & Post-v0.1.0 Verification)

GitHub Actions CI uses `pip install -e ".[mcp,dev]"` so publishing does **not** require regenerating `poetry.lock`. Complete any remaining optional or external runtime verifications below in a Linux/Docker/CI environment:

## Pre-Publish & First-Run Checks
- [ ] **1. Optional — Regenerate `poetry.lock` (`optional`):**
  - CI runs `pip install -e ".[mcp,dev]"` directly from `pyproject.toml`, so updating `poetry.lock` is **optional**. If you also want `poetry install --extras mcp` to work on Linux/macOS, run `poetry lock` on a host where `poetry` runs without Application Control blocks and commit `poetry.lock`.
- [x] **2. Verify GitHub Actions CI (`ci.yml` `quality` job verified in GitHub Actions run #1; manual jobs `NOT RUN ON GITHUB`):**
  - Pushed `master` (`bb2579a`) and confirmed the `quality` job passed on `ubuntu-latest` / Python 3.12 (lint, strict `mypy 1.20.2`, unit suite including FAISS-free NumPy path, and offline replay/simulated mock benchmarks).
  - Manual `e2e` (`workflow_dispatch`, non-blocking `continue-on-error: true`) and `.github/workflows/weekly-report.yml` remain **`NOT RUN ON GITHUB`** (optional follow-up).
- [ ] **3. Optional — Docker Compose, Prometheus, Grafana & Redpanda (`NOT RUNTIME-VERIFIED`):**
  - Run `docker compose up -d` (and `docker compose --profile kafka up -d`) on a host with Docker Desktop/Engine.
  - Verify Prometheus scrapes `/metrics`, Redpanda flows `order-event-demo`, and all 13 panels populate in Grafana. Capture a real screenshot and replace the placeholder in `README.md`.
- [ ] **4. Optional — Claude Desktop / Claude Code Live MCP Interop (`client interop NOT VERIFIED`):**
  - Configure `healtriage-mcp` using `docs/mcp-client-setup.md` and test `ask_the_run`, `triage_failure`, and read-only `heal_locator`.
- [ ] **5. Optional Future Work — Real-Model Runs (`not yet measured`):**
  - Add `ANTHROPIC_API_KEY` locally in `.env` (or run Ollama locally) and run `python -m benchmarks.run --real-model` (`HEALTRIAGE_MAX_COST_USD=5.00`). Replace `not yet measured` rows strictly with observed real outputs.
- [x] **6. Set Owner Config & Create GitHub Repository:**
  - Confirmed `[tool.healtriage]` (`github_owner` / `repo_name`) in `pyproject.toml` and pushed `master` and `v0.1.0` to `gokulkrishnan99/healtriage-qa` per [docs/PUBLISH-GUIDE.md](PUBLISH-GUIDE.md).
