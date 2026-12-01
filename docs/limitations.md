# Honest Limitations & Known Failure Modes

SentinelAI-QA is designed to prove what AI-assisted QA can **safely** automate—and to surface clearly where deterministic systems or humans must take over.

## 1. UI & DOM Boundaries
- **Closed Shadow DOM, `<canvas>`, WebGL, and Cross-Origin `<iframe>`:** Playwright DOM snapshots and the Chaos DOM Mutator operate on standard accessible HTML DOM trees. Elements rendered purely inside `<canvas>`/WebGL or cross-origin frames without accessibility trees cannot be fingerprinted or healed reliably.
- **CAPTCHA & Anti-Bot Gates:** SentinelAI-QA intentionally does **not** bypass CAPTCHAs, bot challenges, or proof-of-work gates. Target applications behind anti-bot interstitials require test-environment bypass flags or authenticated test accounts.
- **Semantic Workflow Changes vs. Locator Drift:** The Locator Healing Agent fixes **selector drift** (renamed IDs, moved nodes, changed tags/wrappers). If a product redesign removes a step, splits one form across two pages, or reverses business logic, the healing gate will (and should) reject healing and flag the failure for human test maintenance.

## 2. Triage & Risk Selection Limits
- **Rules-First Ceiling:** Deterministic rules accurately catch explicit signals (HTTP 5xx, network timeouts, Playwright strict-mode multi-match errors). Subtle functional regressions with HTTP 200 responses still require assertion context or LLM reasoning—and ambiguous cases may abstain.
- **Cold-Start File-to-Test Mapping:** Risk-based test selection relies on historical file-to-test correlation and failure history. On a brand-new repository with zero history, it falls back safely to smoke tests + broad heuristics until run history accumulates.
- **Replay Benchmark Assumptions:** The escape-rate metric is computed by replaying historical commits and failure outcomes; real-world escape rates can differ when novel failure modes appear that had no prior signal in git diffs.

## 3. Infrastructure & Model Trade-offs
- **Mock LLM vs. Live Models:** The deterministic Mock LLM makes CI free, fast, and 100% reproducible, but it tests **pipeline wiring, validation gates, and rules-first logic**—not real-world semantic generalization. Semantic accuracy claims must always cite the nightly Anthropic/Ollama benchmark columns separately from Mock LLM numbers.
- **Single-Node SQLite + FAISS Scale:** Local SQLite + FAISS is intentionally zero-cost and fast for portfolio/team scale (thousands of test runs). Multi-team high-concurrency CI fleets would enable the optional Postgres backend and a dedicated vector service.
