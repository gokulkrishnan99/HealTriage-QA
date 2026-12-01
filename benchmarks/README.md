# Evaluation Harness & Fault-Injection Benchmarks

Built starting in Phase 2 (`benchmarks/`):

- **Locator Healing Suite:** >= 100 deterministic breakages across all 7 Chaos DOM Mutator categories (`id_rename`, `class_change`, `attribute_removal`, `text_change`, `element_moved`, `wrapper_added`, `tag_replaced`) plus adversarial prompt-injection payloads, with a **confidence threshold sweep (`0.50`–`0.95`)** reporting heal rate vs. false-heal rate at each step.
- **Failure Triage Suite:** >= 40 labeled failures across all 7 categories (`locator`, `backend`, `environment`, `data`, `assertion`, `product_defect`, `flaky`), including missing/late `order.confirmed` Kafka event correlation cases.
- **Risk Selection Replay:** Measures suite time saved % vs. escape rate on historical diff/failure traces.
- **Test Generation Quality:** Measures app-pass rate, mutated-build kill rate, and duplicate similarity.

Run `make benchmark` (or `.\scripts\tasks.ps1 benchmark` on Windows; Mock LLM default in CI) or `make benchmark PROVIDER=anthropic` to regenerate the README results table from persisted JSON + SQLite runs.

## Phase 2 Harness Architecture
- **Chaos DOM Mutator (`src/sentinel/engine/chaos_mutator.py`):** Seeded deterministic HTML/SPA mutation via Playwright `page.route`, emitting ground-truth records (`mutation_id`, `type`, `original_locator`, `mutated_selector`, `expected_correct_element`).
- **Mutation Sanity Gate (`verify_mutation_sanity`):** Asserts `original_locator` fails (`count == 0`) AND `expected_correct_element` (`[data-sentinel-gt=...]`) still exists (`count == 1`).
- **Seed Dataset (`benchmarks/datasets/healing_seed_cases.py`):** 21 deterministic cases (3 per mutation type) over saved SauceDemo HTML fixtures in `benchmarks/fixtures/pages/`.
- **Baselines:** `no_ai_retry` (`benchmarks/baselines/no_ai_retry.py`) executes first; `rules_only` and `rules_llm` plug into `benchmarks/run.py` in Phases 3–4.
