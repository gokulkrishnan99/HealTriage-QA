# Release Checklist (Pre-Push & Post-v0.1.0 Verification)

Because `v0.1.0` was built and gated natively on Windows with Application Control active and without Docker Desktop or API keys installed, complete the items below in a full Linux/Docker/CI environment before public launch or pushing `v0.1.0`:

## Before First Push (`git push origin main --tags`)
- [ ] **1. Regenerate `poetry.lock` on a working Poetry host (Required before CI runs):**
  - Run `poetry lock` (or `poetry lock --no-update`) on Linux/macOS/CI-ready machine so the optional `mcp = { version = "^1.2", optional = true }` extra added in `pyproject.toml` is locked cleanly, then commit `poetry.lock` (`ci.yml` executes `poetry install --extras mcp` and will reject an out-of-sync lockfile).
- [ ] **2. Run GitHub Actions CI Once:**
  - Verify `.github/workflows/ci.yml` passes all steps on `ubuntu-latest`, explicitly confirming **strict `mypy 1.20.2`** (`poetry run mypy src`) and the **FAISS parity test** (`test_numpy_vector_index_ranking_tie_breaking_and_faiss_parity` passing with both `faiss` and `numpy` active).
  - Verify `.github/workflows/weekly-report.yml` artifact upload workflow completes cleanly.
  - Remove `"NOT RUN ON GITHUB"` / `"NOT VERIFIED on this host, verified in CI only if CI runs it"` qualifiers from `README.md` only for items directly observed passing in CI.
- [ ] **3. Verify Docker Compose, Prometheus, Grafana & Redpanda Stack:**
  - Install Docker Desktop / Engine and run `docker compose up -d` (plus `docker compose --profile kafka up -d`).
  - Confirm `http://localhost:8000/metrics` is scraped by Prometheus (`UP`), Redpanda demo events flow through `order-event-demo`, and all 13 panels in `dashboards/sentinel-overview.json` populate in Grafana.
  - Capture a **real Grafana dashboard screenshot**, save it under `docs/assets/`, replace the `NOT RUNTIME-VERIFIED` placeholder in `README.md`, and remove `"NOT RUNTIME-VERIFIED"` labels once verified.
- [ ] **4. Verify Live MCP Client Interoperability:**
  - Configure `sentinel-mcp` in **Claude Desktop** and **Claude Code** using the snippet in `docs/mcp-client-setup.md`.
  - Exercise `ask_the_run`, `triage_failure`, and read-only `heal_locator` end-to-end inside a real MCP client, verify secret-canary safety, and update `"client interop NOT VERIFIED"` once confirmed.
- [ ] **5. Optional Real-Model Evaluation (`--real-model`):**
  - Add `ANTHROPIC_API_KEY` to `.env` locally (do not commit `.env`), keep `SENTINEL_MAX_COST_USD=5.00` (or desired budget), and run `python -m benchmarks.run --real-model --real-model-id <verified-model-id>` (plus local Ollama if installed).
  - Replace `"not yet measured"` rows in `README.md` strictly with observed real-model outputs and Wilson intervals.
- [ ] **6. Configure GitHub Repo Settings & Personal Metadata:**
  - Create GitHub repository matching `[tool.sentinel]` (`gokulkrishnan99/sentinel-ai-qa`), set description and topics from `docs/github-metadata.md`, and audit any public email/contact preferences.
