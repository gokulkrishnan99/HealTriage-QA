# ADR-010: Risk-Based Test Selection Agent, Simulated Change History & Causal Splitting

- **Status:** Accepted (Phase 6, amended in Phase 6 Addendum)
- **Date:** 2026-12-02
- **Context:** Target application SauceDemo (`saucedemo.com`) is a hosted third-party demo site with no upstream source repository or 60-commit git regression log. Furthermore, HealTriage-QA's own Playwright E2E suite currently has `31` tests (while `tests/unit` has `71`), which is too small for test selection to yield meaningful runtime savings on the repo itself. To build and stress-test the Risk Selection Agent, we use two cleanly separated evaluations: (1) a scripted offline simulation (`is_simulated=True`) across 108/120 tests and 64 commits, and (2) an end-to-end functional CLI demo against real repo git diffs and real `pytest --collect-only` node IDs.

## Decisions & Provenance Audit

1. **Simulated Change History (`is_simulated=True`) — Plain Provenance:**
   - **How commits and failures were produced:** `generate_simulated_change_history` (`benchmarks/datasets/risk_replay_history.py`, renamed from `generate_real_executed_change_history` during the Phase 6 Addendum provenance audit) generates **64 scripted change-sets (`c001`–`c064`)** from a catalog of 22 templates (`chaos:*` ChaosDOMMutator injections on HTML snapshots, `config:timeout_regression`, `security:sanitizer_disabled`, `triage:locator_rule_disabled`, and `clean:*` commits). Every commit sets `is_simulated=True`.
   - **Where failures come from:** For each scripted commit snapshot, **108 in-memory Python evaluator lambdas** inspect the snapshot DOM (`_locator_exists`, `_locator_text_equals`), app profile dict, sanitizer, or `RulesTriageClassifier`—they do **not** run real Playwright browser E2E tests against live commits. Six designated tests inject independent Bernoulli flip noise (`rng.random() < flaky_rate` in `0.25–0.32`), and durations use deterministic ±10% jitter around scripted base durations.
   - **Planted Mapping Disclosure:** Both `TestCaseSpec.covered_files` and the `files` touched by each fault template were authored together in the same generator. Consequently, the agent's **`97.6%` recall** on the unshifted `c037`–`c064` slice mainly proves that causal co-failure scoring recovers a planted file-to-fault mapping while filtering 6 noisy flaky tests—**not** that it generalizes under arbitrary organizational code churn.
   - **Why Distribution-Shift Testing Is Mandatory:** `generate_shifted_simulated_change_history(..., seed=1337)` evaluates **64 new commits (`s001`–`s064`)** with a different seed, **12 new tests (`120` total)**, renamed files (`login_page.py -> auth_login_page.py`, `checkout_page.py -> order_checkout_page.py`, `inventory_page.py -> catalog_grid.py`), and drifted commit paths omitting HTML fixtures—making static `covered_files` partially stale. Weights remain frozen from original `c001`–`c036` (zero re-tuning).
   - **Why `Run-All` and `Smoke-Only` Share APFD (`0.2504` / `0.2930`):** In `all_node_ids`, the 8 smoke tests occupy positions `0..7`, so `smoke_ids + remaining_ids` forms the **exact same 1..N permutation** as `all_node_ids`. `compute_apfd` scores detection position across the full ordering rather than truncating at budget.
   - **Root Cause of the 3 Escaped Failures (`c058`):** All 3 missed failures occurred on `c058` (`chaos:login_class`, touching `login.html` + `login_page.py`): `test_user_submit_selector[standard_user|problem_user|performance_glitch_user]`. Under `budget=32`, 8 smoke tests fill slots 1–8 leaving `24` non-smoke slots, which were filled by the 24 faster `login` tests; those 3 slower submit-selector checks (`1.7–1.9s`) lost the tie-break.

2. **Strict Chronological Time Split (Zero Future Leakage):**
   - Dev commits `c001`–`c036` (`36` commits) fit `RiskWeights`; held-out commits `c037`–`c064` (`28` commits, `125` scripted failures) and shifted commits `s037`–`s064` (`28` commits, `138` scripted failures) score commit `t` strictly from history `< t` (verified by `test_causal_no_future_leakage_invariant`).
   - Any `LLMAdapter` may only write `narrative_summary`; risk scores and test selection remain 100% deterministic.

3. **Real CLI vs. Benchmark Separation:**
   - `healtriage select` runs `[sys.executable, "-m", "pytest", "--collect-only", "-o", "addopts=", ...]` to discover real pytest node IDs and reads real `git log --name-only` history, writing an `@argfile` list consumable directly by `pytest -o addopts="" @data/selected_tests.txt`.
   - Because this repo's real suites (`71` unit tests running in `< 12s`; `31` E2E tests) are small, the real CLI output (`8/71` selected) is explicitly documented as a **functional demo, not a savings claim**.

4. **Four Mandatory Safety Nets:**
   - **Always-Smoke**, **Cold-Start Full Run**, **Periodic Full Run** (`full_run_interval=10`), and **Low-Confidence Full Run** (`min_confidence`).
