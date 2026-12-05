# HealTriage-QA

[![CI Baseline](https://github.com/gokulkrishnan99/healtriage-qa/actions/workflows/ci.yml/badge.svg)](https://github.com/gokulkrishnan99/healtriage-qa/actions/workflows/ci.yml) *(`quality` job verified in GitHub Actions run #1 on `bb2579a`, `ubuntu-latest`, Python 3.12)*

> Validated, benchmarked AI agents for test failure triage, locator healing, and risk-based test selection.

## What This Is and Is Not

- **What this is:** A **measured engineering prototype** for UI test automation with rules-first triage, DOM fingerprint + embedding + LLM locator healing behind a 6-point Playwright validation gate, AST/subprocess-sandboxed test generation, deterministic code review, read-only SQLite/stdio MCP Q&A, and reproducible benchmark harnesses with Wilson 95% intervals.
- **What this is not:** A **production-proven tool**. Most AI evaluations use a deterministic **mock LLM** (`HEALTRIAGE_LLM_PROVIDER=mock`); real-model runs (`Rules + Anthropic Claude` and `Rules + Ollama (Local)`) are **optional future work** and remain **`not yet measured`** (`ANTHROPIC_API_KEY` not configured; zero paid API calls run). Risk-selection metrics come from a **simulated 64-commit change history** (`is_simulated=True`), feedback loops use a **simulated reviewer policy**, Kafka evidence uses **replayed JSON envelopes**, and external infrastructure (`Docker Compose / Prometheus / Grafana / Redpanda`, manual `e2e` / `weekly-report.yml` workflows, `Claude Desktop / Claude Code` MCP client interop) is explicitly marked `NOT RUNTIME-VERIFIED` / `NOT RUN ON GITHUB` below.

---

## 1. Headline Results Summary

| Capability / Evaluation Slice | Label / Condition | Sample (`n`) | Primary Metric (95% Wilson CI) | Safety / Error / Calibration |
| :--- | :--- | :--- | :--- | :--- |
| **Healing — Paired Offline Replay** | `mock`, `offline_html_replay` | `42` | **92.9%** (`39/42`, `[81.0%, 97.5%]`) | `0.0%` false heal (`0/42`, `[0.0%, 8.4%]`), ECE `0.0204` |
| **Healing — Paired Live SauceDemo** | `mock`, `live` SPA | `42` | **61.9%** (`26/42`, `[46.8%, 75.0%]`) | `0.0%` false heal (`0/42`, `[0.0%, 8.4%]`), ECE `0.3374` |
| **Healing — Full Offline Replay** | `mock`, `offline_html_replay` | `120` | **86.7%** (`104/120`, `[79.4%, 91.6%]`) | `0.0%` false heal (`0/120`, `[0.0%, 3.1%]`), ECE `0.0471` |
| **Healing — Combined Valid Hard Decoys** | `mock`, `offline_html_replay` | `17` valid | **100.0%** (`17/17`, `[81.6%, 100.0%]`) | `0.0%` false heal (`0/17`, `[0.0%, 18.4%]`), ECE `0.0418` |
| **Gate Proof — Plausible-Wrong LLM** | `mock_plausible_wrong` | `110` non-impos. | **100.0%** caught (`110/110`, `[96.6%, 100.0%]`) | **`0` leaked** (`0/120` CI `[0.0%, 3.1%]`), `conf=0.99` blocked |
| **Triage — Held-Out (Rules-Only)** | `deterministic`, synthetic | `35` held-out | **71.4%** (`25/35`, `[54.9%, 83.7%]`) | Macro-F1 `70.6%`, ECE `0.1614` (`not pristine`, see limitations) |
| **Triage — Held-Out (Rules + Mock LLM)** | `mock`, pipeline validation | `35` held-out | **94.3%** (`33/35`, `[81.4%, 98.4%]`) | Macro-F1 `94.2%`, ECE `0.1783` (calibration worsened vs rules) |
| **Triage — Held-Out (Claude / Ollama)** | `real` model (future work) | `35` held-out | **not yet measured** | Optional opt-in `--real-model`; no API key required |
| **Risk Selection — Original Simulation** | `simulated` (`c037`–`c064`) | `125` failures | `73.1%` time saved, **97.6%** recall (`[93.2%, 99.2%]`) | **`2.4%` escape** (`3/125`, `[0.8%, 6.8%]`), APFD `0.9612` |
| **Risk Selection — Distribution Shift** | `simulated` (`seed=1337`) | `138` failures | `78.0%` time saved, **100.0%** recall (`[97.3%, 100.0%]`) | **`0.0%` escape** (`0/138`, `[0.0%, 2.7%]`), APFD `0.9673` |
| **Test Generation Validation** | `mock`, `not pristine` | `18` stories / `22` checks | `17/18` (`94.4%`, `[74.2%, 99.0%]`), `22/22` DOM kills (`[85.1%, 100.0%]`) | Wrong-LLM `12/12` caught (`[75.8%, 100.0%]`), `0` leaked |
| **Code Review (Held-Out / Dev)** | `deterministic`, `not pristine` | `24` held-out / `20` dev | Held-out **100.0%** P/R/F1 (`[86.2%, 100.0%]`); Dev `97.6%` F1 (`[76.4%, 99.1%]`) | Held-out `0.0%` FP (`0/8`); Dev `12.5%` FP (`1/8` clean) |
| **Ask-the-Run Q&A (Std / Paraphrased)** | `mock`, pipeline validation | `32` std (`not pristine`) / `16` para (`pristine`) | Std `100.0%` (`32/32`, `[89.3%, 100.0%]`, `32/32` templates); **Para `43.8%` (`7/16`, `[23.1%, 66.8%]`)** | Exposes brittle keyword-router ceiling on un-templated text |

---

## 2. 30-Second Offline Replay Demo

![HealTriage-QA 30-second offline replay healing demo](docs/assets/demo-replay-heal.gif)

*Caption: Offline replay-page run (`benchmarks/fixtures/pages/login.html`, `heal_id_rename_01`) with `HEALTRIAGE_LLM_PROVIDER=mock`, Playwright Chaos DOM Mutator, rules-first `FailureTriageAgent` (`locator`, `conf=0.85`), `LocatorHealingAgent` (`role=button[name='Login'i]`, `conf=0.96`), all 6 `LocatorValidationGate` checks passing inside Chromium's `render_explainability_html` report, and healed rerun click passing (`30.0s` total; see [90-second demo script & shot list](docs/demo-script-90s.md)).*

### Grafana & Compose Telemetry Status (`NOT RUNTIME-VERIFIED`)

> **Placeholder:** Grafana dashboards ([dashboards/healtriage-overview.json](dashboards/healtriage-overview.json)) and Prometheus/Redpanda wiring ([docker-compose.yml](docker-compose.yml)) are provisioned as code and statically tested against `/metrics`, but **`NOT RUNTIME-VERIFIED`** because Docker Desktop is unavailable on this host. Insert a real Grafana screenshot here after running `docker compose up -d` per [docs/release-checklist.md](docs/release-checklist.md).

---

## 3. Run It in 2 Minutes (Mock LLM, No Docker, No API Key)

Works locally using Python `3.12` or `3.13` (`>=3.12,<3.14` — Python `3.14+` is rejected by `pyproject.toml`) and the deterministic mock LLM (`HEALTRIAGE_LLM_PROVIDER=mock`). Set your GitHub owner/repo once in `[tool.healtriage]` inside [pyproject.toml](pyproject.toml) before publishing:

```bash
git clone https://github.com/gokulkrishnan99/healtriage-qa.git
cd healtriage-qa
# Ensure Python 3.12 or 3.13 (e.g., python3.12 on Linux/macOS, `py -3.12` or your 3.12 python.exe on Windows):
python3.12 -m venv .venv
# Linux/macOS:        source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e ".[mcp]"
```

Run the mock-LLM quick-start (uses offline replay fixtures; requires no Docker, no live `saucedemo.com` calls, and no API keys):

```powershell
copy .env.example .env            # Linux/macOS: cp .env.example .env
python -m benchmarks.run --baseline triage --provider mock --no-update-readme
healtriage ask "What is the current triage accuracy?" --knowledge-db data/knowledge.db --benchmarks-db data/benchmarks.db
# Windows App Control hosts (if unsigned pip .exe shims are blocked):
# python -m healtriage.cli ask "What is the current triage accuracy?" --knowledge-db data/knowledge.db --benchmarks-db data/benchmarks.db
python -m healtriage.reporting.explainability_html
```

**Windows Task Runner (Local `.venv`, No `poetry.exe` or Docker Required):**

```powershell
.\scripts\tasks.ps1 lint                  # Ruff check + format check
.\scripts\tasks.ps1 typecheck             # Strict mypy check (pure-Python 1.18.2 locally)
.\scripts\tasks.ps1 test-unit             # Pytest unit suite + >=80% branch coverage gate
.\scripts\tasks.ps1 test-e2e              # Playwright live SauceDemo suite + Allure output
.\scripts\tasks.ps1 benchmark             # Mock LLM reproducible harness (no API key needed)
```

---

## 4. Key Findings (Including the Negative Ones)

1. **Confidence is not yet discriminative on this dataset:** Healing rate stays flat at `86.7%` across thresholds `0.50`–`0.85` (`0.0%` false heals), and `mock_plausible_wrong` assigns confidence `0.99` to wrong targets—yet `110/110` wrong targets are caught by the **6-point deterministic Playwright Validation Gate**, not by confidence thresholding.
2. **Replay healing (`92.9%`) overstates live SPA healing (`61.9%` on paired `n=42`):** On live SauceDemo, `15/16` abstentions were Chaos Mutator React synthetic-event / CSS `0x0` artifacts (`1/16` genuine healer limit on `#react-burger-menu-btn`), shifting healing ECE from `0.0204` (replay) to `0.3374` (live).
3. **Feedback loop refused threshold change (`status=no_change`):** On `dev` (`n=30` simulated feedback events, `0` false heals, Wilson 95% upper bound `11.3% > 5.0%` target), `FeedbackLoopManager` kept threshold at `0.85` (`trajectory=[0.85, 0.85]`) while gated memory still caught `6/6` stale heals.
4. **Risk selection gains come from a planted-pattern simulation:** The `97.6%` recall (`73.1%` saved, `2.4%` escape on `c058`) measures recovery of file-to-test fault templates defined in the `64`-commit simulator (`is_simulated=True`), not production CI history.
5. **Q&A drops from `100.0%` (`32/32`) to `43.8%` (`7/16`) on blind paraphrases:** All `32/32` standard questions match `route_question` templates verbatim (`not pristine`); on `16` untuned paraphrased/typo/multi-hop/unanswerable questions (`pristine`), overall accuracy is **`43.8%` (`7/16`, CI `[23.1%, 66.8%]`; `33.3%` on answerables)**.
6. **Adding Mock LLM raised triage accuracy (`71.4% -> 94.3%`) but worsened ECE (`0.1614 -> 0.1783`):** Real-model evaluation (`Anthropic Claude` / `Ollama`) is optional future work (`not yet measured`).

---

## 5. Architecture & Honest Limitations

```mermaid
flowchart TD
    App["Target App (SauceDemo or YAML Profile)"] --> Mutator["Chaos DOM Mutator (Playwright page.route)"]
    Mutator --> Runner["Playwright + Pytest Runner (POM + Allure)"]
    Runner --> Bundle["FailureBundle (DOM, Network Errors, Trace, Screenshot, Events)"]
    Bundle --> Redact["PII Redaction & Untrusted DOM Sanitizer"]
    Redact --> Graph["Deterministic-First Agent Pipeline"]

    Graph --> Triage["Failure Triage Agent (Rules-First + Vector Store + LLM)"]
    Graph --> Heal["Locator Healing Agent (Fingerprints + Embeddings + LLM)"]
    Graph --> Risk["Risk-Based Selection Agent (Git Diff + History)"]
    Graph --> Gen["Test Gen + Review Agent (Story -> POM + Mutation Check)"]

    Heal --> Gate["6-Point Deterministic Validation Gate"]
    Gate -->|"Pass & Conf >= Threshold"| Patch["Git Diff Patch Suggestion"]
    Gate -->|"Fail or Low Confidence"| Review["Human Review Queue"]

    Triage --> Store["SQLite + NumPy/FAISS Memory & Feedback Loop"]
    Patch --> Store
    Review --> Store
    Graph --> Explain["ExplainabilityRecord -> Metrics / OTel / HTML / MCP"]
```

Deep dive: [Architecture & Sequence Diagrams](docs/architecture.md) | [One-Page Overview](docs/ARCHITECTURE-AT-A-GLANCE.md) | [Stack Compliance](docs/stack-compliance.md) | [ADRs](docs/design-decisions/ADR-001-rules-first-triage-and-pluggable-llm.md) | [Threat Model](docs/threat-model.md)

### Limitations & Live Stability Note

Known scope boundaries and dataset caveats are tracked in full in [docs/limitations.md](docs/limitations.md) and audited in [docs/claims-audit.md](docs/claims-audit.md):

- **Deterministic Scope Boundaries:** Closed Shadow DOM, `<canvas>`/WebGL, cross-origin `<iframe>`, CAPTCHA/anti-bot gates, and semantic product redesigns deliberately abstain or escalate to human review.
- **Held-Out Hygiene Downgrades (`not pristine`):** Post-held-out formatting/cleanup edits occurred on Phase 3 triage, Phase 7 generation/code review, and Phase 8 standard 32-question Q&A (logged file-by-file in [docs/limitations.md](docs/limitations.md)); Phase 3 & Phase 4 metrics were re-verified unchanged (`diff = 0.0%`).
- **Live SauceDemo E2E Stability Note:** The live `saucedemo.com` site occasionally times out at setup (seen twice in Phase 9 runs on `test_complete_checkout_smoke`); the `0.0%` flake figure came from an earlier 5x run, and CI and the quick-start can use replay pages instead (push/PR CI runs offline replay benchmarks only, with live E2E isolated to a manual non-blocking `workflow_dispatch` job).
- **Environment Constraints (`NOT VERIFIED` Locally vs. CI Status):** `ci.yml` `quality` job (lint, strict `mypy 1.20.2`, unit tests including the FAISS-free NumPy path, and offline mock benchmarks) is **verified in GitHub Actions run #1** on `bb2579a` (`ubuntu-latest`, Python 3.12). Remaining external items: Docker Compose / Prometheus / Grafana / Redpanda live stacks (`NOT RUNTIME-VERIFIED`), manual `e2e` workflow job, `weekly-report.yml`, & `RestGitHubPRClient` (`NOT RUN ON GITHUB`), MCP Desktop/Code interop (`client interop NOT VERIFIED`), and `Rules + Anthropic Claude` / `Ollama` (`not yet measured`, optional future work). Locally, pure-Python `mypy 1.18.2` passed across `56` source files (`1.20.2` verified in CI) and the unit suite passed `94 passed, 0 skipped` (`86.52%` coverage, including `test_numpy_vector_index_ranking_tie_breaking_and_faiss_parity`).

---

## 6. Detailed Evaluation Reference (`make benchmark`)

> Full breakdown regenerated by `make benchmark` (or `.\scripts\tasks.ps1 benchmark`). Phase 3 triage ECE moved from `0.1614` (`rules_only`) to `0.1783` (`rules_llm:mock`). `Rules + Mock LLM` validates deterministic routing and gate pipelines, not real-model semantic generalization.

<!-- BENCHMARK_TABLE_START -->
| Baseline / Configuration | Triage (Held-Out Acc / F1 / LLM%) | Heal Success Rate | False-Heal Rate (Target ~0%) | Abstention Rate | Risk Time Saved / Escape Rate | Avg Latency / Cost per Decision |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Majority-Class (Triage Floor)** | Acc 14.3% / Held-out F1 3.6% (LLM 0%) | n/a | n/a | n/a | n/a | 0.00 ms / $0.0000 |
| **No-AI Retry (Heal Floor)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | n/a | n/a | 5.22 ms / $0.0000 |
| **DOM-Similarity Only (No Emb/LLM)** | n/a | 77.5% / Held-out 79.8% (120/120 valid) | 0.0% | 22.5% (Impos 100%) | n/a | 102.05 ms / $0.0000 |
| **Embeddings Only (HashEmbedder)** | n/a | 85.8% / Held-out 89.3% (120/120 valid) | 0.0% | 14.2% (Impos 100%) | n/a | 97.17 ms / $0.0000 |
| **Rules-Only (Triage)** | Acc 71.4% / Held-out F1 70.6% (LLM 0%) | n/a | n/a | 37.5% | n/a | 0.15 ms / $0.0000 |
| **Rules + Mock LLM (Pipeline Validation)** | Acc 94.3% / Held-out F1 94.2% (LLM 38%) | 86.7% / Held-out 90.5% (120/120 valid) | 0.0% | 13.3% (Impos 100%) | 73.1% / 2.4% | 0.33 ms / $0.0000 |
| **Wrong-LLM Gate Stress Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 99.48 ms / $0.0000 |
| **Plausible-Wrong LLM Gate Test (Mock)** | n/a | 0.0% / Held-out 0.0% (120/120 valid) | 0.0% | 100.0% (Impos 100%) | n/a | 88.83 ms / $0.0000 |
| **Rules + Ollama (Local)** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
| **Rules + Anthropic Claude** | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |
<!-- BENCHMARK_TABLE_END -->

### Live SauceDemo vs. Offline Replay Healing Comparison (Paired `n=42` + Original `n=14`)

> Offline HTML replay (`86.7%` on `n=120`, ECE `0.0471`; `92.9%` on paired `n=42`) is an **upper bound** on static snapshots. Live browser reality on `https://www.saucedemo.com` is lower (**`61.9%`** on `n=42`, ECE `0.3374`; **`50.0%`** on the initial `n=14` slice, ECE `0.4563`) with **`0` false heals** across every run.

| Benchmark Mode & Sample | Cases (Valid Sanity) | Heal Success Rate (95% Wilson CI) | False-Heal Rate (95% Wilson CI) | Abstention Rate | Healing ECE |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Paired Live SauceDemo (`n=42`)** | 42 (42 valid) | **61.9%** (`26/42`, CI `[46.8%, 75.0%]`) | **0.0%** (`0/42`, CI `[0.0%, 8.4%]`) | 38.1% (`16/42`) | **0.3374** |
| **Paired Offline Replay (`n=42`)** | 42 (42 valid) | **92.9%** (`39/42`, CI `[81.0%, 97.5%]`) | **0.0%** (`0/42`, CI `[0.0%, 8.4%]`) | 7.1% (`3/42`) | **0.0204** |
| **Initial Live Subset (`n=14`)** | 14 (14 valid) | **50.0%** (`7/14`, CI `[26.8%, 73.2%]`) | **0.0%** (`0/14`, CI `[0.0%, 21.5%]`) | 50.0% (`7/14`) | **0.4563** |
| **Full Offline Replay (`n=120`)** | 120 (120 valid) | **86.7%** (`104/120`, CI `[79.4%, 91.6%]`) | **0.0%** (`0/120`, CI `[0.0%, 3.1%]`) | 13.3% (`16/120`) | **0.0471** |

- **Root-Cause Classification of Live Abstentions:** Initial `n=14` (`6/7` Chaos Mutator React/CSS artifacts vs `1/7` `#react-burger-menu-btn` genuine limit); Paired `n=42` (`15/16` Chaos Mutator React/CSS artifacts vs `1/16` `#react-burger-menu-btn` genuine limit). Full case logs in [docs/limitations.md](docs/limitations.md).
- **Hard-Decoy Slices (`--baseline healing-hard-decoys`):** Combined `17/17` valid (`7` original + `10` blind replacement, [healing_hard_decoy_cases.py](benchmarks/datasets/healing_hard_decoy_cases.py)) healed at `100.0%` (`[81.6%, 100.0%]`) with `0.0%` false-heal (`[0.0%, 18.4%]`) and ECE `0.0418` (`5/12` original batch excluded pre-eval due to mutation sanity failure).

<details>
<summary>Expand Phase 4–8 Detailed Tables: Threshold Sweep, Gate Rejections, Risk Selection, Generation, Code Review & Q&A</summary>

#### Healing Confidence Calibration & Threshold Sweep (`rules_llm:mock`, `ECE = 0.0471`)

| Threshold | Attempted Heals | Heal Success Rate | False-Heal Rate | Abstention Rate |
| :--- | :--- | :--- | :--- | :--- |
| `0.50` – `0.85` (flat) | 104 / 120 | 86.7% | 0.0% | 13.3% |
| `0.90` | 103 / 120 | 85.8% | 0.0% | 14.2% |
| `0.95` | 94 / 120 | 78.3% | 0.0% | 21.7% |

#### Per-Mutation, Per-Page & Decoy Slices (`rules_llm:mock`, `120` cases; `dev` `11.1%` vs `held_out` `7.1%` impossible)

| Slice | Cases | Healed | Abstained | False-Healed | Heal Rate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `id_rename` *(incl. 10 impossible)* | 36 | 26 | 10 | 0 | 72.2% |
| `class_change` | 14 | 12 | 2 | 0 | 85.7% |
| `attribute_removal` | 14 | 13 | 1 | 0 | 92.9% |
| `text_change` | 14 | 14 | 0 | 0 | 100.0% |
| `element_moved` | 14 | 13 | 1 | 0 | 92.9% |
| `wrapper_added` | 14 | 13 | 1 | 0 | 92.9% |
| `tag_replaced` | 14 | 13 | 1 | 0 | 92.9% |
| `page:login` | 22 | 18 | 4 | 0 | 81.8% |
| `page:inventory` | 49 | 38 | 11 | 0 | 77.5% |
| `page:cart` | 27 | 26 | 1 | 0 | 96.3% |
| `page:checkout_step_one` | 22 | 22 | 0 | 0 | 100.0% |
| `decoy_subset` *(initial 12)* | 12 | 12 | 0 | 0 | 100.0% |

#### Gate-by-Gate Rejection Breakdown (`mock_wrong` vs `mock_plausible_wrong`, `110` non-impossible cases)

| Baseline | Caught | Leaked | `unique_match` | `visible` | `enabled` | `actionable` | `action_succeeds` | `post_action_state_matches` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `rules_llm_wrong_mock` | 110 | 0 | 0 | 0 | 0 | 7 | 5 | 98 |
| `rules_llm_plausible_wrong` | 110 | 0 | 17 | 0 | 0 | 6 | 0 | 87 |

Targeted unit tests in [tests/unit/test_validation_gate.py](tests/unit/test_validation_gate.py) verify all 6 gates independently reject crafted candidates; `test_post_action_assertions_never_reference_ground_truth_or_healtriage_gt` verifies zero oracle leakage.

#### Risk Selection Baselines (`is_simulated=True`, [risk_replay_history.py](benchmarks/datasets/risk_replay_history.py), Budget `32`)

| Baseline | Orig Recall / Escape (`125` fail) | Orig Time Saved / APFD | Shift Recall / Escape (`138` fail) | Shift Time Saved / APFD |
| :--- | :--- | :--- | :--- | :--- |
| **Run All** | 100.0% / 0.0% (`0/125`) | 0.0% / `0.2504` | 100.0% / 0.0% (`0/138`) | 0.0% / `0.2930` |
| **Random (20-seed mean)** | 29.5% / 70.5% (`88/125`) | 70.3% / `0.4981` | 27.0% / 73.0% (`101/138`) | 73.3% / `0.4982` |
| **Smoke-Only (`8` tests)** | 5.6% / 94.4% (`118/125`) | 94.7% / `0.2504` | 5.8% / 94.2% (`130/138`) | 95.1% / `0.2930` |
| **Path Heuristic** | 36.0% / 64.0% (`80/125`) | 71.5% / `0.5154` | 25.4% / 74.6% (`103/138`) | 75.5% / `0.5218` |
| **Recently-Failed-First** | 72.8% / 27.2% (`34/125`) | 70.7% / `0.7726` | 66.7% / 33.3% (`46/138`) | 72.9% / `0.7486` |
| **HealTriage Risk Agent** | **97.6% / 2.4% (`3/125` on `c058`)** | **73.1% / `0.9612`** | **100.0% / 0.0% (`0/138`)** | **78.0% / `0.9673`** |

#### Replayed Kafka Triage, Generation, Review, Q&A & Simulated Feedback

- **Replayed Kafka Envelopes (`10` cases, `kafka_envelope_replay`, [kafka_plugin.py](src/healtriage/agents/kafka_plugin.py)):** `9/10` rule-resolved (`8/8` event rules + `1` locator rule); `triage_kafka_rules_llm:mock` `10/10` (`10.0%` LLM route, ECE `0.1390`), **not live broker**.
- **Test Generation (`mock`, `not pristine`, `18` stories):** `17/18` (`94.4%`, `[74.2%, 99.0%]`) accepted, `22/22` (`100.0%`, `[85.1%, 100.0%]`) DOM-level mutant kills, `3/3` adversarial prompt-injections blocked pre-LLM, `3/3` ambiguous stories abstained, `12/12` wrong-LLM rejected (`0` leaked).
- **Code Review (`deterministic`, `not pristine`):** Held-out `24` snippets -> `100.0%` Macro-F1 (`0/8` clean FP, CI `[0.0%, 32.4%]`); Dev `20` snippets -> `97.6%` Macro-F1 (`1/8` clean FP on `R002`).
- **Ask-the-Run Q&A (`mock`, pipeline validation):** Standard `32/32` (`100.0%`, `not pristine`, `32/32` template matches) vs Blind Paraphrased `7/16` (`43.8%`, `pristine`; `4/12` answerable `33.3%`, `3/4` unanswerable `75.0%`). `Rules + Anthropic Claude` (`--real-model` w/ `HEALTRIAGE_MAX_COST_USD=5.00`) and `Ollama` remain **`not yet measured`**.
- **Simulated Feedback Loop (`n=84` held-out):** `no_change` at threshold `0.85` (`trajectory=[0.85, 0.85]`); `90.5%` heal / `0.0%` false heal before and after (`mem_hits=14`, `mem_assisted=8`, **`stale_caught=6/6`**).
- **Vector Index Equivalence (`numpy` vs `faiss`):** `numpy` is the default vector backend (`HEALTRIAGE_VECTOR_BACKEND=numpy`), matching earlier Phase 3–6 `faiss` metrics (`diff = 0.0%`). Latest local unit suite passed **`94 passed, 0 skipped` (`86.52%` coverage)**, including `test_numpy_vector_index_ranking_tie_breaking_and_faiss_parity`, which confirms the NumPy and FAISS backends return the same top-k sets and scores on tested data while allowing exactly-tied scores to order differently across backends (unit suite including the FAISS-free NumPy path verified in GitHub Actions run #1 on `bb2579a`, `ubuntu-latest`, Python 3.12). Local strict `mypy` passed across `56` source files on pure-Python `1.18.2`; **mypy `1.20.2` verified in CI (GitHub Actions run #1)**.

</details>

---

## 7. Build Progress

| Phase | Milestone | Status |
| :--- | :--- | :--- |
| **0–8** | Core contracts, SauceDemo E2E, Chaos Mutator, Triage, Healing + 6-point Gate, Observability, Risk Selection, Test Gen + Review, `healtriage-mcp` + Q&A + Feedback Loop + Addendum | Complete |
| **9** | Claims audit, README restructure, clean-clone test, 30s replay GIF, 90s demo script, repo hygiene, launch docs, `v0.1.0` tag | Complete |
