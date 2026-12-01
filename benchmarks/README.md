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

- **Locator Healing Suite (`benchmarks/datasets/healing_seed_cases.py`):**
  - **Phase 2:** 21 deterministic cases (3 per Chaos DOM Mutator type across `login.html`, `inventory.html`, `cart.html`, `checkout_step_one.html`) with `verify_mutation_sanity()` enforcing that `original_locator` fails (`count == 0`) while `[data-sentinel-gt]` exists (`count == 1`).
  - **Phase 4 Expansion Plan (`>= 100` cases):** Expand systematically across all 7 mutation types (~15 cases each = 105 total), covering multi-page flows (`login`, `inventory`, `cart`, `checkout_step_one`, `checkout_step_two`), multiple sibling product cards (e.g. Backpack vs. Bike Light vs. Bolt T-Shirt to stress-test false-heal risk), and adversarial DOM injection payloads, plus a `0.50`–`0.95` confidence threshold sweep.
- **Failure Triage Suite (`benchmarks/datasets/triage_cases.py`):**
  - **Phase 3:** 56 synthetic/fault-injected labeled failures across all 7 categories (`locator`, `backend`, `environment`, `data`, `assertion`, `product_defect`, `flaky`), split into **21 dev** (3/category) and **35 held-out** (5/category), including ambiguous conflicts, simulated missing/late `order.confirmed` event fixtures, and adversarial DOM/console prompt-injection cases.
- **Risk Selection Replay (Phase 6):** Measures suite time saved % vs. escape rate on historical diff/failure traces.
- **Test Generation Quality (Phase 7):** Measures app-pass rate, mutated-build kill rate, and duplicate similarity.
