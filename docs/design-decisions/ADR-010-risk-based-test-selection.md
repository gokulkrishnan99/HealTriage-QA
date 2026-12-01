# ADR-010: Risk-Based Test Selection Agent, Real Replay Ground Truth & Causal Splitting

- **Status:** Accepted (Phase 6)
- **Date:** 2026-12-02
- **Context:** Target application SauceDemo (`saucedemo.com`) is a public hosted demo SPA with no upstream source repository we can diff. To prove that Risk-Based Test Selection reduces CI regression time safely while keeping defect escape rate strictly measured, we need (1) an explicit definition of "changes" with genuine executable ground truth (no fabricated failure matrices), (2) a test universe large enough (>= 100 cases) for sub-selection to matter, (3) strict temporal causality so future commits never leak into past scores or weights, and (4) explicit separation of chronic flaky noise from change-induced failures.

## Decisions

1. **Explicit Definition of Changes & Real Executed Ground Truth:**
   - A "change-set" in SentinelAI-QA modifies concrete artifacts in this repository that govern test behavior:
     - App profile config (`apps/saucedemo.yaml`)
     - Page object modules (`src/sentinel/engine/pages/{login,inventory,cart,checkout}_page.py`)
     - Offline replay HTML fixtures (`benchmarks/fixtures/pages/{login,inventory,cart,checkout_step_one}.html`) including Chaos DOM Mutator injections (`id_rename`, `class_change`, `attribute_removal`, `text_change`, `element_moved`, `wrapper_added`, `tag_replaced`)
     - Security sanitizer (`src/sentinel/validation/sanitizer.py`) and triage rules (`src/sentinel/agents/triage.py`).
   - **Real Execution Ground Truth (`is_simulated=False`):** We construct a **108-test offline executable suite** parameterized across login accounts/fields, inventory products/sorts, cart actions, checkout form validation/totals, app profile settings, sanitization, and triage rules. For each of **64 chronological change-sets** (`c001`–`c064`), the harness **actually executes** all 108 checks against that change-set's real snapshot/mutated DOM/config to record the exact `failing_tests` and per-test durations (`is_simulated=False`).
   - **Explicit Flaky Noise Injection (`6` Chronic Flaky Tests):** Six designated parametrized tests experience independent seeded random flips (`flaky_failures`, rate `0.25–0.35` uncorrelated with the diff) so we verify whether the Risk Agent separates flaky churn from diff-correlated regressions.

2. **Strict Chronological Time Split (Zero Future Leakage):**
   - Earlier commits **`c001`–`c036` (`36` change-sets)** form the **development / training window** used to fit deterministic weights and initialize historical co-failure counts.
   - Later commits **`c037`–`c064` (`28` held-out change-sets)** are evaluated causally: when scoring commit `t`, only history with `commit_index < t` is visible. A unit test mutates future commits `>= t` and asserts bit-for-bit identical scores and selections at `t`.

3. **Deterministic Explainable Scoring Model (LLM Never Scores):**
   - `risk_score(test, diff)` combines five deterministic features fitted/configured from `dev` history:
     1. **File-to-Test Coverage & Co-Failure Affinity:** learned from prior `(changed_files, non_flaky_failure)` pairs plus static dependency/coverage overlap.
     2. **Change-Weighted Recent Failure History:** decay-weighted non-flaky failure rate (`0.85**age`), excluding runs flagged as high-flip flaky noise unless those failures correlated with the same files.
     3. **Historical Defect Density:** normalized prior non-flaky defect count.
     4. **Flakiness Separation Penalty:** flip rate (`pass <-> fail` transitions over the last `N=10` runs) reduces the score (`-w_flaky * flip_rate`) so chronically flapping tests do not crowd out real regressions at a fixed budget.
     5. **Duration Efficiency Bonus:** slight preference (`w_dur / duration_s`) for fast, informative checks when risk ties occur.
   - If an `LLMAdapter` is provided, it may **only** generate `narrative_summary`; weights, rankings, and selected node IDs remain 100% deterministic.

4. **Four Mandatory Safety Nets:**
   - **Always-Smoke:** All `is_smoke=True` tests are unconditionally selected first.
   - **Cold-Start Full Run:** With zero prior history, select 100% of the suite.
   - **Periodic Full-Run Fallback:** Every `full_run_interval` (default 10) runs executes the full suite to prevent blind spots and refresh coverage/duration tables.
   - **Low-Confidence Fallback:** If max non-smoke risk score falls below `min_confidence`, select the full suite instead of risking silent misses.

## Consequences

- **Positive:** 100% reproducible, zero-network replay evaluation on >= 100 tests and >= 60 real-executed commits with honest escape rates, APFD, and Wilson 95% confidence intervals.
- **Limitation / Operational Note:** Offline parameterized HTML/config checks run ~1000x faster than launching Chromium per test, enabling 64×108 real executions in seconds; live network/backend timing regressions remain outside pure offline DOM replay. Similarly, `.github/workflows/ci.yml` PR gating is validated statically and marked **`NOT RUN ON GITHUB`** until the repository is pushed.
