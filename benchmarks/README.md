# Evaluation Harness & Fault-Injection Benchmarks

Built starting in Phase 2 (`benchmarks/`):

- **Locator Healing Suite:** >= 100 deterministic breakages across all 7 Chaos DOM Mutator categories (`id_rename`, `class_change`, `attribute_removal`, `text_change`, `element_moved`, `wrapper_added`, `tag_replaced`) plus adversarial prompt-injection payloads, with a **confidence threshold sweep (`0.50`–`0.95`)** reporting heal rate vs. false-heal rate at each step.
- **Failure Triage Suite:** >= 40 labeled failures across all 7 categories (`locator`, `backend`, `environment`, `data`, `assertion`, `product_defect`, `flaky`), including missing/late `order.confirmed` Kafka event correlation cases.
- **Risk Selection Replay:** Measures suite time saved % vs. escape rate on historical diff/failure traces.
- **Test Generation Quality:** Measures app-pass rate, mutated-build kill rate, and duplicate similarity.

Run `make benchmark` (Mock LLM default in CI) or `make benchmark PROVIDER=anthropic` to regenerate the README results table.
