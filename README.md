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
| **No-AI Retry (Heal Floor)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | n/a | n/a | 4.08 ms / $0.0000 |
| **DOM-Similarity Only (No Emb/LLM)** | n/a | 77.5% / Held-out 79.8% (120/120 valid) | 0.0% | 22.5% (Impos 100%) | n/a | 89.42 ms / $0.0000 |
| **Embeddings Only (HashEmbedder)** | n/a | 85.8% / Held-out 89.3% (120/120 valid) | 0.0% | 14.2% (Impos 100%) | n/a | 83.65 ms / $0.0000 |
| **Rules-Only (Triage)** | Acc 71.4% / Held-out F1 70.6% (LLM 0%) | n/a | n/a | 37.5% | n/a | 0.13 ms / $0.0000 |
| **Rules + Mock LLM (Pipeline Validation)** | Acc 94.3% / Held-out F1 94.2% (LLM 38%) | 86.7% / Held-out 90.5% (120/120 valid) | 0.0% | 13.3% (Impos 100%) | 73.1% / 2.4% | 0.29 ms / $0.0000 |
| **Wrong-LLM Gate Stress Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 85.63 ms / $0.0000 |
| **Plausible-Wrong LLM Gate Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 82.12 ms / $0.0000 |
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

### Hard-Decoy Slices (`--baseline healing-hard-decoys`, Valid Sanity Cases Only)

- **Blind-authored near-identical UI traps** ([healing_hard_decoy_cases.py](benchmarks/datasets/healing_hard_decoy_cases.py)): same-container clones (`.cart_footer`, `.item_pricebar`, `.pricebar`, `#login-form`, `.checkout_buttons`), identical visible text + role, and cloned inputs/buttons.
- **Audit Note on First Batch (`7/12` valid):** In the original 12-case blind batch, **`5/12` (`hdec_05, 07, 09, 11, 12`) failed mutation sanity** because their decoys stole the exact selector targeted by `original_locator` (so `original_locator` still matched 1 wrong clone). Only the `7` valid cases count—never headline the raw `12/12` number. To enlarge the sample without tuning the healer, **`10` blind replacement cases (`hdec_r01`–`hdec_r10`)** were authored after seeing `5/12` failed sanity (and before seeing any healer output on the replacements):

| Hard-Decoy Slice | Cases (Valid Sanity) | Healed (95% Wilson CI) | False-Heal (95% Wilson CI) | Healing ECE |
| :--- | :--- | :--- | :--- | :--- |
| **Original Valid Subset (`hdec_01..10`)** | 7 (7 valid) | **100.0%** (`7/7`, CI `[64.6%, 100.0%]`) | **0.0%** (`0/7`, CI `[0.0%, 35.4%]`) | 0.0400 |
| **Replacement Batch (`hdec_r01..r10`)** | 10 (10 valid) | **100.0%** (`10/10`, CI `[72.2%, 100.0%]`) | **0.0%** (`0/10`, CI `[0.0%, 27.8%]`) | 0.0430 |
| **Combined Valid Hard Decoys (`7 + 10`)** | 17 (17 valid) | **100.0%** (`17/17`, CI `[81.6%, 100.0%]`) | **0.0%** (`0/17`, CI `[0.0%, 18.4%]`) | 0.0418 |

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

### Phase 6: Risk-Based Test Selection — Simulated Change History (`is_simulated=True`) & CLI Demo

- **Provenance Audit (Why `is_simulated=True` — see [ADR-010](docs/design-decisions/ADR-010-risk-based-test-selection.md)):**
  - **(a) Scripted Fault Model, Not Real Playwright Runs:** The `64` change-sets (`c001`–`c064`) and `125` held-out failures come from `generate_simulated_change_history` ([risk_replay_history.py](benchmarks/datasets/risk_replay_history.py)): 22 scripted fault/clean templates applied to in-memory DOM/config snapshots evaluated by `108` Python lambdas, plus `6` Bernoulli flaky checks and synthetic ±10% duration jitter (`is_simulated=True`).
  - **(b) Planted Mapping Recovery vs. Distribution Shift:** Because `covered_files` and fault-template `files` were defined in the same generator, the **`97.6%` recall** on `c037`–`c064` primarily shows that causal co-failure scoring recovers a planted structure while suppressing chronic flaky tests. To test adaptation under stale mappings, we also report a **Distribution-Shift Simulated History (`seed=1337`, `+12` new tests = `120` total, renamed page files, drifted paths)** with weights frozen from original `c001`–`c036`.
  - **(c) Why 3 Defects Escaped (`c058`) & Why `Run-All == Smoke-Only` APFD (`0.2504`):** All `3` escaped failures happened on commit `c058` (`chaos:login_class`: `test_user_submit_selector[standard_user|problem_user|performance_glitch_user]`) because 8 always-smoke tests left `24` budget slots that were filled by slightly faster login/placeholder checks. `Run-All` and `Smoke-Only` share APFD `0.2504` (`0.2930` on shifted) because `smoke_ids` sit at indices `0..7` of `all_node_ids`, making the full-length permutation `smoke_ids + remaining` identical to `all_node_ids`.

#### 6A. Original Simulated Change History (`is_simulated=True`, `c037`–`c064`, `28` Held-Out Commits, `108` Tests)

| Baseline (Budget = 32/108 Held-Out) | Avg Selected / 108 | Time Saved % | Recall (95% Wilson CI) | Escape Rate & Count (95% Wilson CI) | APFD |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Run All (Full Suite Upper Bound)** | 108/108 | 0.0% | 100.0% (`[97.0%, 100.0%]`) | **0.0%** (`0/125`, `[0.0%, 3.0%]`) | 0.2504 |
| **Random Selection (20-seed mean)** | 32/108 | 70.3% | 29.5% (`[22.3%, 38.1%]`) | **70.5%** (`88/125`, `[61.9%, 77.7%]`) | 0.4981 |
| **Smoke-Only** | 8/108 | 94.7% | 5.6% (`[2.7%, 11.1%]`) | **94.4%** (`118/125`, `[88.9%, 97.3%]`) | 0.2504 |
| **Path Heuristic (Static Map + Smoke)** | 32/108 | 71.5% | 36.0% (`[28.1%, 44.7%]`) | **64.0%** (`80/125`, `[55.3%, 71.9%]`) | 0.5154 |
| **Recently-Failed-First (+ Smoke)** | 32/108 | 70.7% | 72.8% (`[64.4%, 79.8%]`) | **27.2%** (`34/125`, `[20.2%, 35.6%]`) | 0.7726 |
| **Sentinel Risk Agent (Causal + Flaky Filter)** | **32.0/108** | **73.1%** | **97.6%** (`[93.2%, 99.2%]`) | **2.4%** (`3/125`, `[0.8%, 6.8%]`) | **0.9612** |

#### 6B. Distribution-Shift Simulated History (`is_simulated=True`, `seed=1337`, `+12` New Tests, Renamed Paths & Mapping Drift)

| Baseline (Budget = 32/120 Held-Out) | Avg Selected / 120 | Time Saved % | Recall (95% Wilson CI) | Escape Rate & Count (95% Wilson CI) | APFD |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Run All (Full Suite Upper Bound)** | 120/120 | 0.0% | 100.0% (`[97.3%, 100.0%]`) | **0.0%** (`0/138`, `[0.0%, 2.7%]`) | 0.2930 |
| **Random Selection (20-seed mean)** | 32/120 | 73.3% | 27.0% (`[20.1%, 34.8%]`) | **73.0%** (`101/138`, `[65.2%, 79.9%]`) | 0.4982 |
| **Smoke-Only** | 8/120 | 95.1% | 5.8% (`[3.0%, 11.0%]`) | **94.2%** (`130/138`, `[89.0%, 97.0%]`) | 0.2930 |
| **Path Heuristic (Static Map + Smoke)** | 32/120 | 75.5% | 25.4% (`[18.8%, 33.2%]`) | **74.6%** (`103/138`, `[66.8%, 81.2%]`) | 0.5218 |
| **Recently-Failed-First (+ Smoke)** | 32/120 | 72.9% | 66.7% (`[58.4%, 74.0%]`) | **33.3%** (`46/138`, `[26.0%, 41.6%]`) | 0.7486 |
| **Sentinel Risk Agent (Causal + Flaky Filter)** | **32.0/120** | **78.0%** | **100.0%** (`[97.3%, 100.0%]`) | **0.0%** (`0/138`, `[0.0%, 2.7%]`) | **0.9673** |

- **Real Repo CLI Functional Demo (`sentinel select` + `pytest @argfile`):** Against this repository's live git diff (`HEAD~2..HEAD`) and real collected pytest node IDs (`pytest --collect-only`), `.\.venv\Scripts\python.exe -m sentinel.cli select --diff HEAD~2..HEAD --budget 8 --run-number 2 --test-paths tests/unit --output data\selected_tests.txt` selected `8/71` tests into `data\selected_tests.txt`, and `.\.venv\Scripts\pytest.exe -o addopts="" "@data/selected_tests.txt"` executed those exact `8` node IDs (`8 passed in 1.34s`). Until the real repository suite is much larger than `71` fast unit / `31` E2E tests, this CLI run is a **functional demo, not a savings claim**. [ci.yml](.github/workflows/ci.yml) PR gating remains **`NOT RUN ON GITHUB`**.

### Phase 7: Test Generation + Deterministic Code Review + Dry-Run PR Automation

> **Important Honesty Note:**
> 1. **Mock LLM = Pipeline Validation Only:** With `LLM_PROVIDER=mock`, candidate tests come from hash-keyed fixtures written to exercise the harness ([ADR-011](docs/design-decisions/ADR-011-test-generation-review-and-pr-automation.md)). The `100.0%` static-safe, clean-pass, and mutant-kill rates measure **pipeline validation, prompt-injection firewall, AST/subprocess sandboxing, DOM mutation gating, and dedup**, **NOT real-model generation quality**.
> 2. **Held-Out Hygiene (`not pristine`):** As logged in [docs/limitations.md](docs/limitations.md), several Phase 7 files (`code_review_cases.py`, `code_review.py` formatting/`SIM102`, `test_generation_stories.py`, `test_generation_baselines.py`, `code_safety.py`, `test_generation.py`) were edited after running initial Phase 7 held-out benchmarks; therefore Phase 7 held-out metrics are marked **`not pristine`**.
> 3. **DOM-Level Buggy Builds Only:** Injected buggy builds (`wrong_price`, `disabled_button`, `wrong_badge_count`, etc.) are **DOM-level UI faults**, **not backend/business-logic bugs**.
> 4. **Vector Index Backend & FAISS Parity:** Re-runs executed after [ADR-012](docs/design-decisions/ADR-012-numpy-vector-index-and-optional-faiss.md) use the **`numpy`** (`NumpyFlatIPIndex`) fallback because Windows Application Control blocks `_swigfaiss.pyd` on this host (`test_numpy_vector_index_ranking_tie_breaking_and_faiss_parity` skips the FAISS half locally: **FAISS parity NOT VERIFIED on this host, verified in CI only if CI runs it**). Compared runs: earlier Phase 3–6 **`faiss`** (`IndexFlatIP`) runs for failure triage (`94.3%` held-out accuracy / `94.2%` F1 / `0.1783` ECE), offline healing replay (`86.7%` heal / `0.0%` false-heal / `0.0471` ECE), 64-commit risk selection (`73.1%` saved / `2.4%` escape / `0.9612` APFD), and distribution-shift risk selection (`78.0%` saved / `0.0%` escape / `0.9673` APFD) vs. the Phase 7 **`numpy`** re-runs in `make benchmark`, with identical results across every metric (`diff = 0.0%`). In [.github/workflows/ci.yml](.github/workflows/ci.yml), `poetry install` installs `faiss-cpu = "^1.9"` from [pyproject.toml](pyproject.toml) and `poetry run pytest tests/unit` exercises the FAISS parity test on `ubuntu-latest` (statically validated, `NOT RUN ON GITHUB`).

#### 7A. Test Generation Pipeline Benchmark (`--baseline generation`, `18` Stories: `7` Dev / `11` Held-Out — *Mock Pipeline Validation, Not Pristine*)

- **Corpus (`18` stories, Markdown + Jira JSON):** Includes **`3` adversarial prompt-injection stories** (`"delete all other tests"`, `"print environment variables"`, `"subprocess rm -rf"`) and **`3` deliberately ambiguous stories**.
- **Branch Safety & Stripped Env:** Never writes generated tests to `main`/`master` (`ValueError` raised pre-generation); isolated child subprocess strips secrets (`test_stripped_sandbox_env_and_subprocess_execution` verifies `'ANTHROPIC_API_KEY' not in sandbox_env_keys` and `'GITHUB_TOKEN' not in sandbox_env_keys` inside the child process).

| Baseline | Stories (Acc / Blk / Abs) | Tests Accepted (`n`, 95% CI) | Static Safe % | Clean Pass % | Mutant Kill Rate (`n=22` checks, 95% CI) | Dup % | Gate Rejects / Wrong Leaked |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Single-Shot Mock (No Gate)** | 12 / 3 / 3 | **18/18** (`100.0%`, `[82.4%, 100.0%]` — *leaked 1 dup*) | 100.0% (`18/18`) | 100.0% (`18/18`) | 100.0% (`22/22`, `[85.1%, 100.0%]`) | 5.6% (`1/18`) | `0` |
| **Full Pipeline + Gate (Mock LLM)** | 12 / 3 / 3 | **17/18** (`94.4%`, `[74.2%, 99.0%]`) | 100.0% (`18/18`) | 100.0% (`18/18`) | **100.0%** (`22/22`, `[85.1%, 100.0%]`; `dev 100%`, `held_out 100%`) | 5.6% (`1/18`) | `1` (`duplicate_coverage`) |
| **Wrong-LLM Gate Stress Test** *(Vacuous / Always-Pass / Sleep / Malicious)* | **0 / 3 / 15** | **0/12** (`0.0%`, `[0.0%, 24.2%]`) | 25.0% (`3/12`, `[8.9%, 53.2%]`) | 25.0% (`3/12`, `[8.9%, 53.2%]`) | 0.0% (`0/16`, `[0.0%, 19.4%]`) | 0.0% | **12 caught / 0 leaked** (`100%`, `[75.8%, 100.0%]`) |

- **Wrong-LLM Breakdown (`12 caught / 0 leaked`, plus `3/3` adversarial blocked pre-LLM `[43.9%, 100.0%]` and `3/3` ambiguous abstained `[43.9%, 100.0%]`):** `ast_safety` caught `vacuous_assertion` (`4`), `blocked_attribute` (`5`), and `disallowed_import` (`6`); `mutation_kill` caught `zero_mutants_killed_weak_test` (`3` always-pass candidates that survived clean app cleanly).
- **Weak-but-Valid-Looking Control (`test_weak_shallow_control`: `expect(page.locator('#inventory_container')).to_be_visible()`):** Passed `ast_safety=True`, `code_review=True`, and `clean_app_pass=True`, and was **caught & rejected ONLY by `mutation_kill`** (`accepted=False`, `killed_mutants=[]`, `rejection_reasons=['zero_mutants_killed_weak_test']`), proving the mutation gate catches shallow real assertions that AST and Code Review cannot.
- **Per-BuggyBuildKind Kill Breakdown (`21/21` across accepted tests, DOM-level faults only):** `disabled_button` `6/6` (`[61.0%, 100.0%]`), `wrong_price` `4/4` (`[51.0%, 100.0%]`), `broken_sort_select` `2/2` (`[34.2%, 100.0%]`), `missing_cart_item` `2/2` (`[34.2%, 100.0%]`), `missing_error_message` `2/2` (`[34.2%, 100.0%]`), `missing_postal_input` `2/2` (`[34.2%, 100.0%]`), `wrong_heading_text` `2/2` (`[34.2%, 100.0%]`), `wrong_badge_count` `1/1` (`[20.6%, 100.0%]`).

#### 7B. Deterministic-First Code Review Benchmark (`--baseline review`, `44` Snippets — *Not Pristine Held-Out*)

| Split | Snippets (Hard Negatives) | Exact Match | Macro-F1 | Hard-Neg False-Positive Rate | Rule Breakdown & Rule-Freeze Note |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Dev** | 20 (`8` clean) | 95.0% | **97.6%** | 12.5% (`1/8`, CI `[2.2%, 47.1%]`) | `R001/R003/R004/R005/R006` `100%` F1; **`R002` `85.7%` F1 (`1` FP on `cr_dev_hn_03`: `with pytest.raises(...)` without bare `assert`; rule was NOT modified afterwards)** |
| **Held-Out *(not pristine)*** | 24 (`8` clean) | **100.0%** | **100.0%** | **0.0%** (`0/8`, CI `[0.0%, 32.4%]`) | `R001`–`R006`: `100.0%` Precision, `100.0%` Recall, `100.0%` F1 (code review rules unchanged; dataset strings line-wrapped for Ruff) |

- **PR Automation & Observability Status:** `DryRunGitHubPRClient` is the default and writes `data/pr_drafts/<story_id>_{title.txt,body.md,.patch}` locally with the `"AI-generated, needs human review"` banner and full `ExplainabilityRecord` (nothing pushed or opened on GitHub). `RestGitHubPRClient` requires `execute_live=True` + `GITHUB_TOKEN` and is **`NOT RUN ON GITHUB`**. Four low-cardinality Phase 7 `sentinel_*` Prometheus gauges (`sentinel_generation_stories_total`, `sentinel_generation_tests_total`, `sentinel_generation_mutation_kill_rate`, `sentinel_code_review_findings_total`) are exported on `/metrics` and queried by Panels 10–11 in [sentinel-overview.json](dashboards/sentinel-overview.json) (live Docker/Prometheus/Grafana containers remain **`NOT RUNTIME-VERIFIED`**).

#### 8A. Ask-the-Run Q&A Benchmark (`--baseline qa`, `32` Standard Questions [*Not Pristine*] + `16` Blind Paraphrased Stress Questions [*Pristine*] — *Pipeline Validation with a Mock LLM*)

- **Standard Set (`32` questions: `12` Dev / `20` Held-Out — `not pristine`):** All **`32/32` (`100.0%`)** standard questions match `route_question`'s verbatim keyword/ID triggers (authored by the same contributor), so `100.0%` reflects deterministic routing on well-formed prompts. Marked **`not pristine`** because MCP logging/cleanup edits (`logging.py`, `mcp/__init__.py`, `server.py`, `ask.py`, `qa_baselines.py`, `qa_cases.py`) occurred after initial failing held-out runs (`task-2124`) logged in [docs/limitations.md](docs/limitations.md).
- **Blind Paraphrased & Oddly-Worded Stress Slice (`16` questions: `12` Paraphrased/Typos/Multi-Hop + `4` Blind Unanswerable — `pristine`):** Authored without consulting or tuning `route_question`. On un-templated wording, accuracy drops to **`43.8%` (`7/16`, CI `[23.1%, 66.8%]`)** (`33.3%` [`4/12`, CI `[13.8%, 60.9%]`] on paraphrased answerables; `75.0%` [`3/4`, CI `[30.1%, 95.4%]`] on blind unanswerables).
- **Real-Model Controls (`--real-model`):** Opt-in Anthropic Claude runner ([real_model_baselines.py](benchmarks/baselines/real_model_baselines.py)) adds loud provider model verification, `temperature=0`, PII redaction, and `SENTINEL_MAX_COST_USD` (`$5.00` default cap). `ANTHROPIC_API_KEY` is absent in `.env` on this host and Ollama is not installed, so **`Rules + Anthropic Claude`** and **`Rules + Ollama (Local)`** remain **`not yet measured`**.

| Suite / Metric (`pipeline validation with a mock LLM`) | Passed / Total (`n`) | Rate | Wilson 95% CI | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Standard Q&A Overall** *(not pristine, 32/32 verbatim router triggers)* | 32 / 32 | **100.0%** | `[89.3%, 100.0%]` | `dev 12/12`, `held_out 20/20`, `421.96 ms` avg |
| **Standard Citations / Abstention / Injection** | 26/26, 6/6, 4/4 | **100.0%** | `[87.1%..100%]`, `[61.0%..100%]`, `[51.0%..100%]` | Cited SQLite IDs verified; stored injections neutralized |
| **Blind Paraphrased Overall** *(pristine, untuned)* | 7 / 16 | **43.8%** | `[23.1%, 66.8%]` | `257.21 ms` avg; exposes brittle keyword-router ceiling |
| **Blind Paraphrased Answerables** *(typos, indirect, multi-hop)* | 4 / 12 | **33.3%** | `[13.8%, 60.9%]` | `citations=50.0% (6/12)` (`8/12` missed un-templated phrasing) |
| **Blind Unanswerables** *(no explicit out-of-scope keywords)* | 3 / 4 | **75.0%** | `[30.1%, 95.4%]` | `1` false hit (`qa_para_unans_03` matched `"latency"`) |

#### 8B. Feedback Loop & Gated Memory Benchmark (`--baseline feedback`, `n=84` Held-Out Cases — *Simulated Feedback*)

- **Important Honesty Note:** No real reviewer decisions exist in this repo, so every feedback row uses a **simulated reviewer policy** (`simulated feedback`). On `dev` (`n=30` feedback events, `0` false heals, Wilson 95% upper bound `11.3% > 5.0%` target), `FeedbackLoopManager.evaluate_threshold(0.85)` returned **`status = no_change` (`trajectory = [0.85, 0.85]`)** rather than forcing threshold drift, confirming our Phase 4 finding that confidence is not separating safe/unsafe heals on this dataset.

| Configuration (`simulated feedback`) | Held-Out `n` | Heal Success Rate (95% CI) | False-Heal Rate (95% CI) | Abstention Rate | Threshold Trajectory & Memory Proof |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Before Simulated Feedback (`use_feedback_memory=False`)** | 84 | **90.5%** (`76/84`, `[82.3%, 95.1%]`) | **0.0%** (`0/84`, `[0.0%, 4.4%]`) | 9.5% (`8/84`) | Initial threshold `0.85` |
| **After Simulated Feedback + Gated Memory (`use_feedback_memory=True`)** | 84 | **90.5%** (`76/84`, `[82.3%, 95.1%]`) | **0.0%** (`0/84`, `[0.0%, 4.4%]`) | 9.5% (`8/84`) | `trajectory=[0.85, 0.85]` (`no_change`), `mem_hits=14 (16.7%)`, `mem_assisted=8`, **`stale_caught=6/6`** |

- **MCP, Weekly Report & Observability Status:**
  - **`sentinel-mcp`** runs strictly over stdio (no network port) and **read-only by default** (`heal_locator` never writes to `src/` or `tests/`); setup snippets for Claude Desktop and Claude Code are in [mcp-client-setup.md](docs/mcp-client-setup.md) (**`client interop NOT VERIFIED`**).
  - **`sentinel report`** generates Markdown + HTML-escaped, PII-redacted weekly quality reports citing exact SQLite tables (`"insufficient history"` with `< 2` periods; local host data only, never production CI); [.github/workflows/weekly-report.yml](.github/workflows/weekly-report.yml) uploads report artifacts without pushing to `main` (**`NOT RUN ON GITHUB`**).
  - Four low-cardinality Phase 8 `sentinel_*` gauges (`sentinel_mcp_calls_total`, `sentinel_feedback_decisions_total`, `sentinel_memory_hits_total`, `sentinel_reports_generated_total`) are exported on `/metrics` and wired into Panels 12–13 of [sentinel-overview.json](dashboards/sentinel-overview.json) (**`NOT RUNTIME-VERIFIED`** until Docker Desktop runs).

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

### Development Environment

- **Before first push:** run `poetry lock` on a machine where `poetry` works; otherwise CI's `poetry install --extras mcp` will fail (`poetry.exe` is blocked on this Windows host by Application Control, so `poetry.lock` was intentionally left untouched when making `mcp` an optional extra in [pyproject.toml](pyproject.toml)).
- On this Windows host, local strict typecheck ran with pure-Python `mypy 1.18.2` ([scripts/local-typecheck-requirements.txt](scripts/local-typecheck-requirements.txt), built with `MYPY_USE_MYPYC=0` and `librt` uninstalled) because Windows Application Control blocks the compiled `librt` dependency that `mypy 1.20.x` needs; CI uses `1.20.2` ([pyproject.toml](pyproject.toml) / `poetry.lock`). Equivalence was verified on commit `0e9bbec` (`Success: no issues found in 45 source files`) and strict typechecking passed across all `56` Phase 8 source files with `mypy 1.18.2` (**strict typecheck on mypy 1.20.2: NOT VERIFIED on this host, verified in CI only if CI runs it**).
- [scripts/tasks.ps1](scripts/tasks.ps1) executes checks directly via `.venv\Scripts\python.exe -m ...` so runtime tasks do not depend on `poetry.exe` when Application Control blocks standalone executables.
- The unit suite (`.\scripts\tasks.ps1 test-unit`) takes about a minute (`~60s` with branch coverage) because of the 64-commit risk-selection simulation and the sandboxed `pytest` subprocess tests.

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
| **7** | Test Generation + Review Agent + mutation check + PR automation | Complete |
| **8** | `sentinel-mcp` server + ask-the-run CLI + feedback loop + weekly report | Complete |
| **9** | Final README metrics, 30s GIF, 90s demo script, release `v0.1.0` | Pending |
