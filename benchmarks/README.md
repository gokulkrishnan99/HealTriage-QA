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
- **Confidence Calibration (ECE):** Expected Calibration Error across 10 uniform confidence bins (`|empirical_accuracy - avg_confidence|` weighted by bin count).

---

## 2. Phase 2–4 Suites

- **Locator Healing Suite (`benchmarks/datasets/healing_full_cases.py`):**
  - **Phase 4 (`120` cases):** `36` dev + `84` held-out across all 7 Chaos DOM Mutator types and 4 SauceDemo replay pages (`login.html`, `inventory.html`, `cart.html`, `checkout_step_one.html`), including **`12` decoy + adversarial prompt-injection cases** and **`10` impossible (removed-element) cases** where the correct action is `ABSTAIN`. Every case runs `verify_mutation_sanity()` (or removal sanity) plus the 6-point `LocatorValidationGate` in headless Chromium (`offline_html_replay` mode), and sweeps thresholds `0.50`–`0.95`.
- **Failure Triage Suite (`benchmarks/datasets/triage_cases.py`):**
  - **Phase 3:** 56 synthetic/fault-injected labeled failures across all 7 categories (`locator`, `backend`, `environment`, `data`, `assertion`, `product_defect`, `flaky`), split into **21 dev** (3/category) and **35 held-out** (5/category), including ambiguous conflicts, simulated missing/late `order.confirmed` event fixtures, and adversarial DOM/console prompt-injection cases.
- **Risk Selection Replay (Phase 6):** Measures suite time saved % vs. escape rate on historical diff/failure traces.
- **Test Generation Quality (Phase 7):** Measures app-pass rate, mutated-build kill rate, and duplicate similarity.
