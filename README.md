# SentinelAI-QA

> **Self-healing, self-explaining test automation with measured trust.**

---

## 1. Demo

> **[Placeholder — Phase 9]** 30-second GIF: *locator breaks -> Failure Triage Agent classifies -> Locator Healing Agent passes 6-point validation gate -> git-diff patch applied & rerun passes -> Grafana dashboard updates.*

---

## 2. Benchmark Results (`make benchmark`)

> All metrics below are generated reproducibly by `make benchmark` (or `.\scripts\tasks.ps1 benchmark` on Windows) across the fault-injection harness. Rows/cells not yet run display `not yet measured`, and metrics that do not apply to a baseline display `n/a` (definitions in [benchmarks/README.md](benchmarks/README.md)). Triage labels are synthetic/fault-injected (`21` dev / `35` held-out), so triage metrics are **indicative, not general**. Zero numbers are fabricated.

<!-- BENCHMARK_TABLE_START -->
| Baseline / Configuration | Triage (Held-Out Acc / F1 / LLM%) | Heal Success Rate | False-Heal Rate (Target ~0%) | Abstention Rate | Risk Time Saved / Escape Rate | Avg Latency / Cost per Decision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Majority-Class (Triage Floor)** | Acc 14.3% / Held-out F1 3.6% (LLM 0%) | n/a | n/a | n/a | n/a | 0.00 ms / $0.0000 |
| **No-AI Retry (Heal Floor)** | n/a | 0.0% (21/21 valid) | 0.0% | n/a | n/a | 2.71 ms / $0.0000 |
| **Rules-Only** | Acc 71.4% / Held-out F1 70.6% (LLM 0%) | not yet measured | not yet measured | 37.5% | not yet measured | 0.13 ms / $0.0000 |
| **Rules + Mock LLM (CI)** | Acc 94.3% / Held-out F1 94.2% (LLM 38%) | not yet measured | not yet measured | 0.0% | not yet measured | 0.22 ms / $0.0000 |
| **Rules + Ollama (Local)** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
| **Rules + Anthropic Claude** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
<!-- BENCHMARK_TABLE_END -->

### Baseline Suite Stability (5x Consecutive SauceDemo E2E Runs)
- **Pre-fix (synchronous `.is_visible()`):** 2/5 full suite passes (`47/50` test executions, `6.0%` flake rate; `test_complete_checkout_smoke` intermittently failed immediately after `finish_checkout()`).
- **Post-fix (Playwright auto-waiting `wait_for` + web-first `expect(...)`):** **5/5 full suite passes (`50/50` test executions, `0.0%` flake rate)**.

---

## 3. Architecture

```mermaid
flowchart TD
    App["Target App (SauceDemo or YAML Profile)"] --> Mutator["Chaos DOM Mutator (Playwright page.route)"]
    Mutator --> Runner["Playwright + Pytest Runner (POM + Allure)"]
    Runner --> Bundle["FailureBundle (DOM, HAR, Trace, Screenshot, Kafka)"]
    Bundle --> Redact["PII Redaction & Untrusted DOM Sanitizer"]
    Redact --> Graph["LangGraph Orchestrator"]

    Graph --> Triage["Failure Triage Agent (Rules-First + FAISS + LLM)"]
    Graph --> Heal["Locator Healing Agent (Fingerprints + Embeddings + LLM)"]
    Graph --> Risk["Risk-Based Selection Agent (Git Diff + History)"]
    Graph --> Gen["Test Gen + Review Agent (Story -> POM + Mutation Check)"]

    Heal --> Gate["6-Point Deterministic Validation Gate"]
    Gate -->|"Pass & Conf >= Threshold"| Patch["Git Diff Patch Suggestion"]
    Gate -->|"Fail or Low Confidence"| Review["Human Review Queue"]

    Triage --> Store["SQLite + FAISS Memory & Feedback Loop"]
    Patch --> Store
    Review --> Store
    Graph --> Explain["ExplainabilityRecord -> Prometheus / Grafana / OTel / MCP"]
```

Deep dive: [Architecture & Sequence Diagrams](docs/architecture.md) | [ADRs](docs/design-decisions/ADR-001-rules-first-triage-and-pluggable-llm.md) | [Threat Model](docs/threat-model.md)

---

## 4. Run It in 2 Minutes

```bash
git clone https://github.com/gokulkrishnan99/sentinel-ai-qa.git
cd sentinel-ai-qa
cp .env.example .env
make install
make demo        # Runs SauceDemo + Chaos DOM Mutator + Mock LLM triage & validated heal
```

**Windows PowerShell (without `make` or Docker):**

```powershell
.\scripts\tasks.ps1 setup      # Installs project-local Python 3.12, Poetry, deps & Chromium via uv
.\scripts\tasks.ps1 test-unit  # Runs pytest unit suite with >=80% coverage gate
.\scripts\tasks.ps1 test-e2e   # Runs Playwright SauceDemo suite + Allure output
```

> **Single Config for Repo Owner:** Update `[tool.sentinel]` (`github_owner` / `repo_name`) in [pyproject.toml](pyproject.toml); GitHub Actions derives Pages URLs automatically from repository context.

---

## 5. Honest Limitations

AI cannot safely replace deterministic assertions or understand full product redesigns on its own. Known boundaries documented in [docs/limitations.md](docs/limitations.md):
- Closed Shadow DOM, `<canvas>`/WebGL, cross-origin `<iframe>` elements, and CAPTCHA/anti-bot gates are out of scope.
- Locator healing repairs **selector drift** only—semantic workflow changes deliberately fail the 6-point gate and escalate to human review.
- Mock LLM CI benchmarks validate deterministic rules, validation gates, and pipeline wiring; semantic LLM generalization is measured separately in nightly Anthropic/Ollama runs.

---

## 6. Build Progress

| Phase | Milestone | Status |
| :--- | :--- | :--- |
| **0** | Architecture, repo scaffold, core contracts, ADRs, threat model, risks | Complete |
| **1** | Playwright + Pytest + Allure SauceDemo suite, Docker, CI baseline | Complete |
| **2** | Chaos DOM Mutator + evaluation harness skeleton + Mock LLM | Complete |
| **3** | Failure Triage Agent + SQLite/FAISS knowledge store + triage benchmark | Complete |
| **4** | Locator Healing Agent + 6-point validation gate + 100+ heal benchmark | Pending |
| **5** | Prometheus + Grafana + OpenTelemetry + explainability HTML report | Pending |
| **6** | Risk-Based Test Selection Agent + replay benchmark | Pending |
| **7** | Test Generation + Review Agent + mutation check + PR automation | Pending |
| **8** | `sentinel-mcp` server + ask-the-run CLI + feedback loop + weekly report | Pending |
| **9** | Final README metrics, 30s GIF, 90s demo script, release `v0.1.0` | Pending |
