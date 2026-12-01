# Project Risk Register

This register tracks technical, benchmark, and operational risks across Phases 0–9 and their concrete mitigations.

| ID | Risk | Likelihood | Impact | Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| **R1** | **Python 3.12 vs. 3.14 local wheel mismatch** (`faiss-cpu`, `torch`/`sentence-transformers` may lack prebuilt wheels on Python 3.14 on Windows) | High | Medium | Pin `python = ">=3.12,<3.15"` in `pyproject.toml`, target Python 3.12 in CI/Docker and Poetry virtualenv (`uv python install 3.12` / `poetry env use 3.12`), and keep core contracts testable independently. |
| **R2** | **External SauceDemo downtime or rate-limiting in CI** | Medium | High | Use Playwright `page.route` replay fixtures / local static snapshot fallback for deterministic benchmarks (`benchmarks/`) while running live SauceDemo smoke tests in E2E with clear retry/skip diagnostics. |
| **R3** | **False Heal (healing to wrong clickable element)** | Medium | Critical | Enforce all 6 deterministic checks in `ValidationGateResult`, require `post_action_state_matches`, emit `git diff` patches only (never silent overwrites), and treat false-heal rate > 0% as a benchmark regression failure. |
| **R4** | **Benchmark overfitting / data leakage** | Medium | High | Separate calibration/tuning examples from held-out Chaos DOM Mutator test cases and labeled triage fixtures; seed random generators deterministically and report confusion matrices openly. |
| **R5** | **LLM API cost spike or rate limits during nightly runs** | Medium | Medium | Rules-first triage filters obvious failures before calling any LLM; enforce per-run token budgets, prompt truncation, and `cost_usd` tracking in `ExplainabilityRecord` + Prometheus. |
| **R6** | **Prompt injection from untrusted DOM content** | Low–Med | High | Strip scripts/comments, redact PII/secrets, wrap DOM in data-only delimiters, forbid LLM tool-calling from page content, and test injection payloads in `benchmarks/`. |
| **R7** | **Flaky E2E tests inflating heal or risk metrics** | Medium | Medium | Separate `flaky` taxonomy in Triage Agent; track retry pass rates independently from locator drift; isolate deterministic benchmark runs from live network jitter. |
