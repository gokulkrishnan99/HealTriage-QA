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
| **No-AI Retry (Heal Floor)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | n/a | n/a | 3.37 ms / $0.0000 |
| **DOM-Similarity Only (No Emb/LLM)** | n/a | 77.5% / Held-out 79.8% (120/120 valid) | 0.0% | 22.5% (Impos 100%) | n/a | 80.17 ms / $0.0000 |
| **Embeddings Only (HashEmbedder)** | n/a | 85.8% / Held-out 89.3% (120/120 valid) | 0.0% | 14.2% (Impos 100%) | n/a | 78.06 ms / $0.0000 |
| **Rules-Only (Triage)** | Acc 71.4% / Held-out F1 70.6% (LLM 0%) | n/a | n/a | 37.5% | n/a | 0.12 ms / $0.0000 |
| **Rules + Mock LLM (Pipeline Validation)** | Acc 94.3% / Held-out F1 94.2% (LLM 38%) | 86.7% / Held-out 90.5% (120/120 valid) | 0.0% | 13.3% (Impos 100%) | 73.1% / 2.4% | 0.21 ms / $0.0000 |
| **Wrong-LLM Gate Stress Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 78.69 ms / $0.0000 |
| **Plausible-Wrong LLM Gate Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 70.19 ms / $0.0000 |
| **Rules + Ollama (Local)** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
| **Rules + Anthropic Claude** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
<!-- BENCHMARK_TABLE_END -->

### Live SauceDemo vs. Offline Replay Healing Comparison (Paired `n=42` + Original `n=14`)

> **Important:** Offline HTML replay (`86.7%` on `n=120`, ECE `0.0471`; `92.9%` on paired `n=42`) is an **upper bound** on static snapshots. Live browser reality on `https://www.saucedemo.com` is lower (**`61.9%`** on `n=42`, ECE `0.3374`; **`50.0%`** on the initial `n=14` slice, ECE `0.4563`) with **`0` false heals** across every run. Because `n=14` and `n=42` have wide statistical uncertainty, Wilson 95% intervals are shown below alongside every rate.

| Benchmark Mode & Sample | Cases (Valid Sanity) | Heal Success Rate (95% Wilson CI) | False-Heal Rate (95% Wilson CI) | Abstention Rate | Healing ECE |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Paired Live SauceDemo (`n=42`)** | 42 (42 valid) | **61.9%** (`26/42`, CI `[46.8%, 75.0%]`) | **0.0%** (`0/42`, CI `[0.0%, 8.4%]`) | 38.1% (`16/42`) | **0.3374** |
| **Paired Offline Replay (`n=42`)** | 42 (42 valid) | **92.9%** (`39/42`, CI `[81.0%, 97.5%]`) | **0.0%** (`0/42`, CI `[0.0%, 8.4%]`) | 7.1% (`3/42`) | **0.0204** |
| **Initial Live Subset (`n=14`)** | 14 (14 valid) | **50.0%** (`7/14`, CI `[26.8%, 73.2%]`) | **0.0%** (`0/14`, CI `[0.0%, 21.5%]`) | 50.0% (`7/14`) | **0.4563** |
| **Full Offline Replay (`n=120`)** | 120 (120 valid) | **86.7%** (`104/120`, CI `[79.4%, 91.6%]`) | **0.0%** (`0/120`, CI `[0.0%, 3.1%]`) | 13.3% (`16/120`) | **0.0471** |

- **Why the Calibration Gap Exists (`0.0204` Replay vs. `0.3374` Live):** Lexical/DOM matching assigns confidence `[0.90, 1.00]` (mean `0.9565` on `n=42`) identically in both environments, matching `92.9%` empirical accuracy on static HTML (`ECE = 0.0204`), whereas live React SPA mutations trigger JS/CSS runtime side-effect failures (`61.9%` empirical accuracy → `0.3374` gap) that static DOM features cannot predict.
- **Root-Cause Classification of Live Abstentions (No Agent Tuning Performed):**
  - **Initial `n=14` Live Subset (`7` abstentions):** **`6/7` Chaos Mutator React/CSS artifacts** (`live_moved_01`, `live_moved_02`, `live_wrap_02`, `live_tag_02` detach React synthetic event bindings when nodes move/replace so clicks no longer navigate; `live_text_01` overwrites inner DOM/text on a React button; `live_cls_02` strips `.shopping_cart_link` CSS dimensions causing `visible=False`) vs. **`1/7` genuine healer limit** (`live_text_02` on `#react-burger-menu-btn` picked `"Close Menu"` instead of the text-mutated `"MenuNav"` button, rejected cleanly by `unique_match`).
  - **Paired `n=42` Live Run (`16` abstentions):** **`15/16` Chaos Mutator React/CSS artifacts** (React handler loss / router transition timing on `pair_cls_04/06`, `pair_txt_04/05`, `pair_mov_01/02/06`, `pair_wrp_02/03/04`, `pair_tag_02/03/04/05`, and CSS `0x0` collapse on `pair_cls_02`) vs. **`1/16` genuine healer limit** (`pair_txt_02` `#react-burger-menu-btn` matched `"Close Menu"`). By contrast, on the identical offline fixtures (`n=42`), the only `3` failures were `pair_cls_02`, `pair_wrp_03`, and `pair_tag_03` (`a.shopping_cart_link` selector synthesis). Full case logs in [docs/limitations.md](docs/limitations.md).

### Gate-Coverage Honesty & Unit-Level Proof

- **Confidence `0.99` Did Not Save Bad Heals — The Gate Did:** In `rules_llm_plausible_wrong` (`confidence = 0.99` on every suggestion), `110/110` wrong targets were rejected (`0` leaked), broken down by first failing gate: `unique_match = 17`, `visible = 0`, `enabled = 0`, `actionable = 6`, `action_succeeds = 0`, `post_action_state_matches = 87`. Confidence thresholding alone would have passed every single one; deterministic post-action state and gate checks are the actual safety mechanism.
- **Unit-Level Proof of All 6 Gates (Not Benchmark Numbers):** Because benchmark `plausible_wrong` never triggered `visible`, `enabled`, or `action_succeeds` individually (`0` counts), targeted unit tests in [tests/unit/test_validation_gate.py](tests/unit/test_validation_gate.py) verify with crafted candidates (duplicate matches, hidden node, disabled node, overlay-intercepted trial click, throwing click action, and mismatched post-action DOM state) that **all 6 gates can independently reject** when earlier gates pass.
- **Anti-Oracle-Leakage Test:** Unit test `test_post_action_assertions_never_reference_ground_truth_or_sentinel_gt` verifies pre-mutation post-action assertions never reference `data-sentinel-gt` or ground-truth IDs and that `extract_dom_candidates` strips all `data-sentinel-*` attributes.

### Hard-Decoy Slice (`--baseline healing-hard-decoys`, Separate Blind `n=12`)

- **Blind-authored near-identical UI traps** ([healing_hard_decoy_cases.py](benchmarks/datasets/healing_hard_decoy_cases.py)): same-container clones (`.cart_footer`, `.item_pricebar`, `.pricebar`, `#login-form`, `.checkout_buttons`), identical visible text + role (`Checkout`, `Remove`, `Cancel`, `Continue`), duplicated inventory buttons, and cloned inputs with swapped `data-test`/`placeholder`/`name`.
- **Measured result (zero agent tuning):** **`7/12` passed mutation sanity** (`original_locator` broke) and **`7/7` healed (`100.0%`, 95% CI `[64.6%, 100.0%]`, `0/7` false heals)**; overall **`12/12` (`100.0%`, 95% CI `[75.8%, 100.0%]`)** targeted the true node (`ECE = 0.0475`).
- **Why `5/12` failed mutation sanity (`hdec_05, 07, 09, 11, 12`):** When a cloned decoy steals the exact removed attribute or class (`[data-test="username"]`, `[placeholder="First Name"]`, `[name="postalCode"]`, `input.btn_primary`), `original_locator` still matches `1` node (the wrong clone!) instead of failing in Playwright—so `verify_mutation_sanity` flags those 5 cases cleanly as broken-selector non-failures.

### Baseline Suite Stability (5x Consecutive SauceDemo E2E Runs — Live Site)
- **Pre-fix (synchronous `.is_visible()`):** 2/5 full suite passes (`47/50` test executions, `6.0%` flake rate; `test_complete_checkout_smoke` intermittently failed immediately after `finish_checkout()`).
- **Post-fix (Playwright auto-waiting `wait_for` + web-first `expect(...)`):** **5/5 full suite passes (`50/50` test executions, `0.0%` flake rate)**.
- **Offline Replay vs. Live Runs:** The `120`-case and `42`-case `offline_html_replay` suites run deterministically against saved SauceDemo HTML snapshots ([benchmarks/fixtures/pages/](benchmarks/fixtures/pages)); E2E tests and the live healing runs target `https://www.saucedemo.com`.

### Phase 4 Addendum: Honest Healing Calibration & Slice Breakdowns

- **Confidence Discrimination Caveat (`rules_llm:mock`):** Heal rate stays **flat at `86.7%`** across thresholds `0.50`–`0.85` (`104/120`, `0.0%` false-heal at every threshold), dropping only at `0.90` (`85.8%`) and `0.95` (`78.3%`). Consequently, **confidence is not yet discriminative on this dataset** and does not yet justify `0.85` empirically (`heal_ece = 0.0471` offline; `0.3374` live `n=42`).
- **Split Composition (`dev` 77.8% vs `held_out` 90.5%):** `dev` contains **`36` cases** (`28` standard mutations, `4` decoy/adversarial, `4` impossible = **`11.1%` impossible**), whereas `held_out` contains **`84` cases** (`70` standard mutations, `8` decoy/adversarial, `6` impossible = **`7.1%` impossible**). Because impossible cases correctly abstain, `dev` has a lower raw heal percentage.

<details>
<summary>Expand Measured Breakdowns: Threshold Sweep, Healing Calibration & Per-Mutation/Page/Decoy Slices</summary>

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
| **decoy_subset (initial 12)** | **12** | **12** | **0** | **0** | **100.0%** |

#### Gate-by-Gate Rejection Breakdown (`mock_wrong` vs `mock_plausible_wrong`, 110 non-impossible cases)

| Baseline | Total Wrong Targets | Caught | Leaked | `unique_match` | `visible` | `enabled` | `actionable` | `action_succeeds` | `post_action_state_matches` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `rules_llm_wrong_mock` | 110 | 110 | 0 | 0 | 0 | 0 | 7 | 5 | 98 |
| `rules_llm_plausible_wrong` *(real visible enabled WRONG target / decoys)* | 110 | 110 | 0 | 17 | 0 | 0 | 6 | 0 | 87 |

</details>

### Phase 5: Observability, Explainability HTML & Replayed Kafka Envelopes

- **Prometheus + FastAPI `/metrics` (No Pushgateway):** `sentinel.api.app` serves `/health`, `/metrics`, `/decisions`, and `/explainability` reading directly from local SQLite (`data/sentinel.db` and `data/benchmarks.db`) with strict low-cardinality label sanitization (no CSS/XPath selectors, URLs, or PII in metric labels).
- **Provisioned Grafana Dashboard (`dashboards/sentinel-overview.json`):** Unit tests statically verify `docker-compose.yml`, Prometheus scrape config, Grafana provisioning YAML/JSON, and assert every `sentinel_*` metric queried in Grafana is exported by `/metrics`.
- **OpenTelemetry Tracing:** `sentinel.observability.tracing` defaults to local `data/traces.jsonl` (`JSONLSpanExporter`) with optional OTLP export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, capturing `sentinel.triage`, `sentinel.heal`, and `sentinel.validation_gate` plus all 6 child gate spans (`sentinel.gate.*`).
- **XSS-Safe Explainability HTML Report:** `.\scripts\tasks.ps1 explainability-report` (or `make explainability-report`) renders an offline CSP-protected static report (`data/explainability_report.html`) with `PIIRedactor` + strict `html.escape(..., quote=True)`.
- **Replayed Kafka Envelopes Triage Check (`--baseline triage-kafka`, `10` cases, `kafka_envelope_replay`):** Exercises `KafkaEventEvidenceProvider` ([kafka_plugin.py](src/sentinel/agents/kafka_plugin.py)) on serialized message envelopes (**NOT** a live broker, **NOT RUNTIME-VERIFIED** against Redpanda):
  - **`9/10` easy by construction via deterministic rules:** `event:order.confirmed` rule fired `BACKEND` on all `8/8` `MISSING` (3), `LATE` (3), and `ERROR`/malformed (2) envelopes (`triage_kafka_rules_only`: `10/10`, ECE `0.1650`); `stacktrace` locator rule fired on `1/10`; only `1/10` (`kfk_ok_assert_02` weak `AssertionError`) routed to Mock LLM (`triage_kafka_rules_llm:mock`: `10/10`, LLM route `10.0%`, ECE `0.1390`).
- **Docker Compose & Kafka Profile Status (`NOT RUNTIME-VERIFIED`):** `docker-compose.yml` wires `sentinel-api`, `prometheus`, `grafana`, plus optional `profiles: ["kafka"]` (`redpanda` + `order-event-demo`). Because neither Docker nor `promtool` is installed on this host, **Docker Compose container startup, live Prometheus scraping, Grafana rendering, and live Redpanda broker messaging remain `NOT RUNTIME-VERIFIED`** locally.

### Phase 6: Risk-Based Test Selection & Causal Replay (`c037`–`c064`, `108` Tests, `64` Commits)

- **Real Executed Offline Ground Truth ([ADR-010](docs/design-decisions/ADR-010-risk-based-test-selection.md)):** Because SauceDemo has no upstream source repo to diff, change-sets (`c001`–`c064`) modify concrete repo artifacts (page fixtures mutated via Chaos DOM Mutator, page objects, `apps/saucedemo.yaml`, `sanitizer.py`, `triage.py`) and **actually execute all `108` parameterized checks** per commit (`is_simulated=False`), with `6` independent seeded flaky tests (`0.25–0.32` flip probability) to test noise filtering.
- **Strict Chronological Causality:** Weights fit strictly on earlier dev commits (`c001`–`c036`); later held-out commits (`c037`–`c064`, `28` commits, `125` real failures) score each commit `t` strictly from history `< t` (causal non-leakage tested in [test_risk_selection.py](tests/unit/test_risk_selection.py)). All safety nets—always-smoke, cold-start full run, periodic full run, and low-confidence full run—are deterministic; optional LLM output is restricted strictly to prose narrative.

| Baseline (Budget = 32/108 Held-Out) | Avg Selected / 108 | Time Saved % | Recall (95% Wilson CI) | Escape Rate & Count (95% Wilson CI) | APFD |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Run All (Full Suite Upper Bound)** | 108/108 | 0.0% | 100.0% (`[97.0%, 100.0%]`) | **0.0%** (`0/125`, `[0.0%, 3.0%]`) | 0.2504 |
| **Random Selection (20-seed mean)** | 32/108 | 70.3% | 29.5% (`[22.3%, 38.1%]`) | **70.5%** (`88/125`, `[61.9%, 77.7%]`) | 0.4981 |
| **Smoke-Only** | 8/108 | 94.7% | 5.6% (`[2.7%, 11.1%]`) | **94.4%** (`118/125`, `[88.9%, 97.3%]`) | 0.2504 |
| **Path Heuristic (Static Map + Smoke)** | 32/108 | 71.5% | 36.0% (`[28.1%, 44.7%]`) | **64.0%** (`80/125`, `[55.3%, 71.9%]`) | 0.5154 |
| **Recently-Failed-First (+ Smoke)** | 32/108 | 70.7% | 72.8% (`[64.4%, 79.8%]`) | **27.2%** (`34/125`, `[20.2%, 35.6%]`) | 0.7726 |
| **Sentinel Risk Agent (Causal + Flaky Filter)** | **32.0/108** | **73.1%** | **97.6%** (`[93.2%, 99.2%]`) | **2.4%** (`3/125`, `[0.8%, 6.8%]`) | **0.9612** |

- **Escape-Rate & Heuristic Comparison:** At a 32-test budget (~73.1% runtime reduction), Sentinel Risk Agent reduced escapes from **`64.0%` (`80/125`)** on static path mapping and **`27.2%` (`34/125`)** on recently-failed-first down to **`2.4%` (`3/125`, 95% CI `[0.8%, 6.8%]`)**, reaching **`0.9612` APFD**—while still leaving **3 escaped defects** at 30% capacity (hence mandatory periodic and low-confidence full-suite safety nets).
- **CLI & PR Workflow (`NOT RUN ON GITHUB`):** `sentinel select --diff <range> --budget <N or Xm/Xs>` writes a pytest node-ID list and is wired into [ci.yml](.github/workflows/ci.yml) for `pull_request` runs; [ci.yml](.github/workflows/ci.yml) has been validated statically and is **`NOT RUN ON GITHUB`**.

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
| **6** | Risk-Based Test Selection Agent + 64-commit replay benchmark + CLI + Grafana wiring | Complete |
| **7** | Test Generation + Review Agent + mutation check + PR automation | Pending |
| **8** | `sentinel-mcp` server + ask-the-run CLI + feedback loop + weekly report | Pending |
| **9** | Final README metrics, 30s GIF, 90s demo script, release `v0.1.0` | Pending |
