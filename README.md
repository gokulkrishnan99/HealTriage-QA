# SentinelAI-QA

> **Self-healing, self-explaining test automation with measured trust.**

---

## 1. Demo

> **[Placeholder — Phase 9]** 30-second GIF: *locator breaks -> Failure Triage Agent classifies -> Locator Healing Agent passes 6-point validation gate -> git-diff patch applied & rerun passes -> Grafana dashboard updates.*

---

## 2. Benchmark Results (`make benchmark`)

> All metrics below are generated reproducibly by `make benchmark` (or `.\scripts\tasks.ps1 benchmark` on Windows) across the fault-injection harness. Rows/cells not yet run display `not yet measured`, and metrics that do not apply to a baseline display `n/a` (definitions in [benchmarks/README.md](benchmarks/README.md)). Triage labels are synthetic/fault-injected (`21` dev / `35` held-out), so triage metrics are **indicative, not general**. **Important:** `Rules + Mock LLM (CI)` measures **pipeline validation and routing with a deterministic mock LLM, not real-model capability**. Also note that Phase 3 triage ECE rose from `0.1614` (`rules_only`) to `0.1783` (`rules_llm:mock`), which is tracked as a known calibration weakness to examine on real Anthropic/Ollama runs. Zero numbers are fabricated.

<!-- BENCHMARK_TABLE_START -->
| Baseline / Configuration | Triage (Held-Out Acc / F1 / LLM%) | Heal Success Rate | False-Heal Rate (Target ~0%) | Abstention Rate | Risk Time Saved / Escape Rate | Avg Latency / Cost per Decision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Majority-Class (Triage Floor)** | Acc 14.3% / Held-out F1 3.6% (LLM 0%) | n/a | n/a | n/a | n/a | 0.00 ms / $0.0000 |
| **No-AI Retry (Heal Floor)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | n/a | n/a | 5.38 ms / $0.0000 |
| **DOM-Similarity Only (No Emb/LLM)** | n/a | 77.5% / Held-out 79.8% (120/120 valid) | 0.0% | 22.5% (Impos 100%) | n/a | 95.88 ms / $0.0000 |
| **Embeddings Only (HashEmbedder)** | n/a | 85.8% / Held-out 89.3% (120/120 valid) | 0.0% | 14.2% (Impos 100%) | n/a | 94.90 ms / $0.0000 |
| **Rules-Only (Triage)** | Acc 71.4% / Held-out F1 70.6% (LLM 0%) | n/a | n/a | 37.5% | n/a | 0.18 ms / $0.0000 |
| **Rules + Mock LLM (Pipeline Validation)** | Acc 94.3% / Held-out F1 94.2% (LLM 38%) | 86.7% / Held-out 90.5% (120/120 valid) | 0.0% | 13.3% (Impos 100%) | not yet measured | 0.27 ms / $0.0000 |
| **Wrong-LLM Gate Stress Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 99.45 ms / $0.0000 |
| **Plausible-Wrong LLM Gate Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 87.84 ms / $0.0000 |
| **Rules + Ollama (Local)** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
| **Rules + Anthropic Claude** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
<!-- BENCHMARK_TABLE_END -->

### Baseline Suite Stability (5x Consecutive SauceDemo E2E Runs — Live Site)
- **Pre-fix (synchronous `.is_visible()`):** 2/5 full suite passes (`47/50` test executions, `6.0%` flake rate; `test_complete_checkout_smoke` intermittently failed immediately after `finish_checkout()`).
- **Post-fix (Playwright auto-waiting `wait_for` + web-first `expect(...)`):** **5/5 full suite passes (`50/50` test executions, `0.0%` flake rate)**.
- **Offline Replay vs. Live Runs:** The 120-case healing benchmark runs deterministically in `offline_html_replay` mode against saved SauceDemo HTML snapshots (`benchmarks/fixtures/pages/`); the E2E suite and the 14-case `healing-live` subset run live against `https://www.saucedemo.com`.

### Phase 4 Addendum: Honest Healing Calibration, Slices & Plausible-Wrong Gate Proof

- **Confidence Discrimination Caveat (`rules_llm:mock`):** Heal rate stays **flat at `86.7%`** across thresholds `0.50`–`0.85` (`104/120`, `0.0%` false-heal at every threshold), dropping only at `0.90` (`85.8%`) and `0.95` (`78.3%`). Consequently, **confidence is not yet discriminative on this dataset** and does not yet justify `0.85` empirically (`heal_ece = 0.0471` offline; `0.4563` live).
- **Split Composition (`dev` 77.8% vs `held_out` 90.5%):** `dev` contains **`36` cases** (`28` standard mutations, `4` decoy/adversarial, `4` impossible = **`11.1%` impossible**), whereas `held_out` contains **`84` cases** (`70` standard mutations, `8` decoy/adversarial, `6` impossible = **`7.1%` impossible**). Because impossible cases correctly abstain, `dev` has a lower raw heal percentage.

<details>
<summary>Expand Measured Breakdowns: Threshold Sweep, Healing Calibration, Per-Mutation/Page/Decoy Slices, Plausible-Wrong Gates & Live SauceDemo Subset</summary>

#### Healing Confidence Calibration (`rules_llm:mock`, `ECE = 0.0471`)

| Confidence Bin | Count | Avg Confidence | Empirical Heal Rate |
| :--- | :--- | :--- | :--- |
| [0.0, 0.1] | 4 | 0.0000 | 0.0% |
| [0.7, 0.8] | 6 | 0.7675 | 0.0% |
| [0.8, 0.9] | 2 | 0.8466 | 50.0% |
| [0.9, 1.0] | 108 | 0.9570 | 95.4% |

#### Per-Mutation, Per-Page & Decoy Slices (`rules_llm:mock`, 120 cases)

| Slice | Cases | Healed | Abstained | False-Healed | Heal Rate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| mutation:`id_rename` *(incl. all 10 impossible)* | 36 | 26 | 10 | 0 | 72.2% |
| mutation:`class_change` | 14 | 12 | 2 | 0 | 85.7% |
| mutation:`attribute_removal` | 14 | 13 | 1 | 0 | 92.9% |
| mutation:`text_change` | 14 | 14 | 0 | 0 | 100.0% |
| mutation:`element_moved` | 14 | 13 | 1 | 0 | 92.9% |
| mutation:`wrapper_added` | 14 | 13 | 1 | 0 | 92.9% |
| mutation:`tag_replaced` | 14 | 13 | 1 | 0 | 92.9% |
| page:`login` | 22 | 18 | 4 | 0 | 81.8% |
| page:`inventory` | 49 | 38 | 11 | 0 | 77.5% |
| page:`cart` | 27 | 26 | 1 | 0 | 96.3% |
| page:`checkout_step_one` | 22 | 22 | 0 | 0 | 100.0% |
| **decoy_subset (adversarial + injection)** | **12** | **12** | **0** | **0** | **100.0%** |

#### Gate-by-Gate Rejection Breakdown (`mock_wrong` vs `mock_plausible_wrong`, 110 non-impossible cases)

| Baseline | Total Wrong Targets | Caught | Leaked | `unique_match` | `visible` | `enabled` | `actionable` | `action_succeeds` | `post_action_state_matches` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `rules_llm_wrong_mock` | 110 | 110 | 0 | 0 | 0 | 0 | 7 | 5 | 98 |
| `rules_llm_plausible_wrong` *(real visible enabled WRONG target / decoys)* | 110 | 110 | 0 | 17 | 0 | 0 | 6 | 0 | 87 |

#### Live SauceDemo Subset (`--baseline healing-live`, `execution_mode=live_saucedemo`, 14 cases)

- **Measured result:** `14/14` valid sanity, **`7/14` healed (`50.0%`)**, **`0/14` false-healed (`0.0%`)**, `7/14` safely abstained (`50.0%`), `heal_ece = 0.4563`, avg latency `90.57 ms`.
- **Slice detail:** `id_rename` 2/2 (100%), `attribute_removal` 2/2 (100%), `class_change` 1/2 (50%), `wrapper_added` 1/2 (50%), `tag_replaced` 1/2 (50%), `text_change` 0/2 (0%), `element_moved` 0/2 (0%).
- **Why live React SPA differs from offline HTML replay:** Directly mutating React-managed DOM nodes (`element_moved`, `tag_replaced` on `#cancel`, `class_change` on `a.shopping_cart_link`) can detach React's synthetic event handlers or remove badge styling visibility; the 6-point gate detects those broken side effects (`post_action_state_matches`, `visible`, `unique_match`) and safely abstains instead of emitting false heals.

</details>

### Phase 5: Observability, Explainability HTML & Kafka Event Evidence

- **Prometheus + FastAPI `/metrics` (No Pushgateway):** `sentinel.api.app` serves `/health`, `/metrics`, `/decisions`, and `/explainability` reading directly from local SQLite (`data/sentinel.db` and `data/benchmarks.db`) with strict low-cardinality label sanitization (no CSS/XPath selectors, URLs, or PII in metric labels).
- **Provisioned Grafana Dashboard (`dashboards/sentinel-overview.json`):** Unit tests statically verify `docker-compose.yml`, Prometheus scrape config, Grafana provisioning YAML/JSON, and assert every `sentinel_*` metric queried in Grafana is exported by `/metrics`.
- **OpenTelemetry Tracing:** `sentinel.observability.tracing` defaults to local `data/traces.jsonl` (`JSONLSpanExporter`) with optional OTLP export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, capturing `sentinel.triage`, `sentinel.heal`, and `sentinel.validation_gate` plus all 6 child gate spans (`sentinel.gate.*`).
- **XSS-Safe Explainability HTML Report:** `.\scripts\tasks.ps1 explainability-report` (or `make explainability-report`) renders an offline CSP-protected static report (`data/explainability_report.html`) with `PIIRedactor` + strict `html.escape(..., quote=True)`.
- **Separate Kafka-Plugin Event Triage Slice (`--baseline triage-kafka`, `10` cases):** Evaluates `KafkaEventEvidenceProvider` (`src/sentinel/agents/kafka_plugin.py`) in `kafka_envelope_replay` mode across missing (`3`), late (`3`), malformed/error (`2`), and healthy (`2`) `order.confirmed` envelopes (kept strictly separate from Phase 3 simulated fixtures):
  - `triage_kafka_rules_only`: **`10/10` (`100.0%` Acc / `100.0%` Macro F1)**, LLM route `0.0%`, ECE `0.1650`
  - `triage_kafka_rules_llm:mock`: **`10/10` (`100.0%` Acc / `100.0%` Macro F1)**, LLM route `10.0%`, ECE `0.1390`
- **Docker Compose & Kafka Profile Status (`NOT RUNTIME-VERIFIED`):** `docker-compose.yml` wires `sentinel-api`, `prometheus`, `grafana`, plus optional `profiles: ["kafka"]` (`redpanda` + `order-event-demo`). Because neither Docker nor `promtool` is installed on this host, **Docker Compose container startup, live Prometheus scraping, Grafana rendering, and live Redpanda broker messaging are `NOT RUNTIME-VERIFIED`** locally (verified statically and in-process via FastAPI/SQLite unit tests).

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
| **4** | Locator Healing Agent + 6-point validation gate + 100+ heal benchmark | Complete |
| **5** | Prometheus + Grafana + OpenTelemetry + explainability HTML report + Kafka profile | Complete |
| **6** | Risk-Based Test Selection Agent + replay benchmark | Pending |
| **7** | Test Generation + Review Agent + mutation check + PR automation | Pending |
| **8** | `sentinel-mcp` server + ask-the-run CLI + feedback loop + weekly report | Pending |
| **9** | Final README metrics, 30s GIF, 90s demo script, release `v0.1.0` | Pending |
