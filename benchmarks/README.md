# Evaluation Harness & Fault-Injection Benchmarks

Built incrementally across Phases 2–6 (`benchmarks/`):

Run `make benchmark` (or `.\scripts\tasks.ps1 benchmark` on Windows; Mock LLM default in CI) or `make benchmark PROVIDER=anthropic` to regenerate the README results table from persisted JSON + SQLite runs.

---

## 1. Precise Metric Definitions

- **Heal Success Rate:** Fraction of valid mutated cases (`valid_sanity == True`) where the proposed locator passes all 6 deterministic Playwright validation gates **and** matches the ground-truth element (`[data-sentinel-gt="<mutation_id>"]`).
- **False-Heal Rate:** Fraction of cases where a locator passes syntactic/visibility checks or is emitted as a heal, yet targets the **wrong** DOM node (`!= [data-sentinel-gt]`). Target is `~0%`.
- **Abstention Rate:** Fraction of cases where an agent explicitly withholds an automated fix (`DecisionAction.ABSTAIN` or `HUMAN_REVIEW`, or `rules_only` triage marking a case `ambiguous`) because confidence is below threshold or deterministic signals conflict.
- **`n/a` vs. `not yet measured`:**
  - **`n/a`** is shown when a metric does not apply to a baseline by design (e.g., `No-AI Retry` never decides/abstains—it either recovers the original selector or fails; `Majority-Class` only predicts triage labels and never heals).
  - **`not yet measured`** is shown when a baseline or provider has not yet been executed in the current build phase.
- **Triage Accuracy & Macro F1:** Evaluated separately on the **dev split** (used to author general heuristics) and the **held-out split** (never used during rule tuning).
- **LLM-Routing Rate:** Share of triage cases where deterministic rules were absent or conflicted, triggering an `LLMAdapter` call.
- **Confidence Calibration (ECE):** Expected Calibration Error across 10 uniform confidence bins (`|empirical_accuracy - avg_confidence|` weighted by bin count), computed both for triage decisions (`triage_ece`) and healing decisions (`heal_ece`, comparing predicted confidence against verified `healed` outcome).
- **Per-Slice & Plausible-Wrong Gate Breakdown:** Every healing run outputs per-mutation-type slices, per-page slices, the 12-case decoy subset, split composition (`dev` vs `held_out`), and per-gate rejection attribution (`unique_match`, `visible`, `enabled`, `actionable`, `action_succeeds`, `post_action_state_matches`) for stress tests.

---

## 2. Phase 2–4 Suites

- **Locator Healing Suite (`benchmarks/datasets/healing_full_cases.py`):**
  - **Phase 4 (`120` cases):** `36` dev (`28` standard mutations, `4` decoy/adversarial, `4` impossible = `11.1%` impossible) + `84` held-out (`70` standard mutations, `8` decoy/adversarial, `6` impossible = `7.1%` impossible) across all 7 Chaos DOM Mutator types and 4 SauceDemo replay pages (`login.html`, `inventory.html`, `cart.html`, `checkout_step_one.html`). Every case runs `verify_mutation_sanity()` (or removal sanity) plus the 6-point `LocatorValidationGate` in headless Chromium (`offline_html_replay` mode), and sweeps thresholds `0.50`–`0.95`.
  - **Paired Live SauceDemo vs. Offline Replay (`--baseline healing-paired`, `42` cases):** `6` cases per each of the `7` Chaos DOM Mutator types executed identically against live `https://www.saucedemo.com` (`paired_live`, `live_saucedemo`) and saved HTML snapshots (`paired_replay`, `offline_html_replay`), reported side-by-side with Wilson 95% confidence intervals.
  - **Blind Hard-Decoy Slices (`--baseline healing-hard-decoys`):** Evaluated and reported separately as `hard_decoy_original_7` (the 7 valid cases from the initial 12-case batch, excluding the 5 cases `hdec_05/07/09/11/12` whose decoys stole `original_locator` and failed mutation sanity), `hard_decoy_replacement_10` (10 blind replacement cases guaranteed to break `original_locator`), and `hard_decoy_combined_17` (`7 + 10`), each with Wilson 95% confidence intervals.
  - **Replayed Kafka Envelopes Triage (`--baseline triage-kafka`, `10` cases):** Evaluates `KafkaEventEvidenceProvider` on serialized `kafka_envelope_replay` records (`is_simulated=True`, **not a live broker**, `NOT RUNTIME-VERIFIED` against Redpanda).
  - **Plausible-Wrong Mock LLM Stress Test (`rules_llm_plausible_wrong:mock_plausible_wrong`):** Returns a real, visible, enabled WRONG element on the page (preferring the injected decoy button when present) at confidence `0.99`, measuring which specific gate catches each bad heal (`110 caught / 0 leaked`: `unique_match=17`, `actionable=6`, `post_action_state_matches=87`). Independent per-gate rejection for all 6 gates (`visible`, `enabled`, `actionable`, `action_succeeds`, `unique_match`, `post_action_state_matches`) is verified separately via unit tests in `tests/unit/test_validation_gate.py`.
- **Failure Triage Suite (`benchmarks/datasets/triage_cases.py`):**
  - **Phase 3:** 56 synthetic/fault-injected labeled failures across all 7 categories (`locator`, `backend`, `environment`, `data`, `assertion`, `product_defect`, `flaky`), split into **21 dev** (3/category) and **35 held-out** (5/category), including ambiguous conflicts, simulated missing/late `order.confirmed` event fixtures, and adversarial DOM/console prompt-injection cases.
- **Simulated Risk Selection History (Phase 6 + Addendum, `--baseline risk`):**
  - **Simulated Change History (`is_simulated=True`):** `108` in-memory Python evaluator checks across `64` scripted fault-template commits (`c001`–`c036` dev weight-fitting / `c037`–`c064` causal held-out replay), plus `6` Bernoulli noisy flaky tests.
  - **Distribution-Shift Simulated History (`is_simulated=True`, `seed=1337`):** `120` checks (`+12` new tests) and `64` commits (`s001`–`s064`) with renamed files and drifted paths making static `covered_files` stale; weights remain frozen from original `c001`–`c036`. Both slices report selection size, time saved %, recall, **escape rate & count** with Wilson 95% CI, and **APFD**. Real-repo `sentinel select` runs via `pytest --collect-only` + `@data/selected_tests.txt` are documented as a functional CLI demo only (not a CI savings claim).
- **Test Generation Quality (Phase 7, `--baseline generation`, `18` stories: `7` dev / `11` held-out — *not pristine*):** Evaluates `gen_single_shot_no_gate:mock` (leaks 1 duplicate), `gen_full_pipeline:mock` (`17/18` non-duplicate accepted), `test_weak_shallow_control`, and wrong-answer stress test `gen_wrong_llm:mock` (vacuous, always-pass, fixed-sleep, and malicious code) in a stripped-env Playwright subprocess against DOM-level buggy builds (`src/sentinel/engine/buggy_builds.py`), with per-`BuggyBuildKind` Wilson 95% CIs. Explicitly labeled **"pipeline validation with a mock LLM"** (not generation quality) and **DOM-level UI faults only** (not backend business logic).
- **Code Review Quality (Phase 7, `--baseline review`, `44` snippets: `20` dev / `24` held-out — *not pristine*):** Evaluates deterministic rules `SENTINEL-R001`..`R006` + clean hard negatives, reporting per-rule precision, recall, F1, exact match rate, and false-positive rate (`SENTINEL-R002` dev FP `1/8` left unchanged after held-out evaluation).
- **Vector Index Backend Provenance ([ADR-012](../docs/design-decisions/ADR-012-numpy-vector-index-and-optional-faiss.md)):** Phase 2–6 benchmarks initially ran on `faiss` (`IndexFlatIP`) and were re-executed identically on the `numpy` (`NumpyFlatIPIndex`) fallback after Windows Application Control blocked `_swigfaiss.pyd`.
