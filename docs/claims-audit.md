# Claims Audit (`docs/claims-audit.md`)

Every numerical metric and architectural capability claim across `README.md`, `docs/`, `CHANGELOG.md`, and `docs/launch/` is mapped below to the saved benchmark artifact (`run_id` / file) or automated test that verifies it. Any external dependency or infrastructure item not executed on this host is marked unverified.

---

## 1. Metric Traceability Matrix

| Claimed Number / Result | Artifact (`benchmarks/results/` or Test) | Recorded `run_id` / Verification Target | Qualifier / Integrity Status |
| :--- | :--- | :--- | :--- |
| **Paired Live SauceDemo Healing:** `61.9%` (`26/42`, `[46.8%, 75.0%]`), `0.0%` false heal (`[0.0%, 8.4%]`), ECE `0.3374`, `16` abstentions (`15` Chaos/React, `1` healer limit) | `paired_live_mock_latest.json` | `paired_live-adfed0e4` (`--baseline healing-paired`) | `mock` reranker + live `https://www.saucedemo.com` |
| **Paired Offline Replay Healing:** `92.9%` (`39/42`, `[81.0%, 97.5%]`), `0.0%` false heal (`[0.0%, 8.4%]`), ECE `0.0204` | `paired_replay_mock_latest.json` | `paired_replay-e838cc53` (`--baseline healing-paired`) | `mock` reranker + `offline_html_replay` upper bound |
| **Initial Live Subset (`n=14`):** `50.0%` (`7/14`, `[26.8%, 73.2%]`), `0.0%` false heal (`[0.0%, 21.5%]`), ECE `0.4563` | `rules_llm_live_subset_mock_latest.json` | `live_subset-d4043911` (`--baseline healing-live`) | `mock` reranker + live `https://www.saucedemo.com` |
| **Full Offline Replay (`n=120`):** `86.7%` (`104/120`, `[79.4%, 91.6%]`), `0.0%` false heal (`[0.0%, 3.1%]`), ECE `0.0471`, flat sweep `0.50`–`0.85`, `dev 77.8%` vs `held_out 90.5%` | `rules_llm_mock_latest.json` | `rules_llm-a6ee7cc8` (`--baseline all`) | `mock` reranker + `offline_html_replay`; Phase 4 numbers unchanged (`diff = 0.0%` vs `b782074`) |
| **DOM-Only / Embeddings-Only / No-AI Floor (`n=120`):** `77.5%` (ECE `0.1274`), `85.8%` (ECE `0.0603`), `0.0%` | `dom_similarity_only_none_latest.json`, `embeddings_only_hash_latest.json`, `no_ai_retry_none_latest.json` | `dom_similarity_only-3a9cbf9e`, `embeddings_only-920f0fba`, `no_ai_retry-66661377` | Deterministic / `HashEmbedder`, `offline_html_replay` |
| **Hard-Decoy Valid Slices (`7`, `10`, `17` combined):** `100.0%` (`17/17`, `[81.6%, 100.0%]`), `0.0%` false heal (`[0.0%, 18.4%]`), ECE `0.0418` (`5/12` excluded for failed mutation sanity) | `hard_decoy_original_7_mock_latest.json`, `hard_decoy_replacement_10_mock_latest.json`, `hard_decoy_combined_17_mock_latest.json` | `hard_decoy_original_7-69892bc0`, `hard_decoy_replacement_10-3fcc13a5`, `hard_decoy_combined_17-b3e8ae37` | `mock` + `offline_html_replay`; replacement `10/10` batch is `pristine` |
| **Plausible-Wrong & Wrong-LLM Gate Proof (`n=110` non-impos.):** `100.0%` (`110/110`, `[96.6%, 100.0%]`) caught, `0` leaked (`unique_match=17`, `actionable=6`, `post_action_state_matches=87`) | `rules_llm_plausible_wrong_mock_plausible_wrong_latest.json`, `rules_llm_wrong_mock_mock_wrong_latest.json` | `rules_llm_plausible_wrong-c9ca5f1d`, `rules_llm_wrong_mock-6761d902` | `mock_plausible_wrong` / `mock_wrong`; all 6 gates independently proven in `tests/unit/test_validation_gate.py` |
| **Triage Held-Out (`n=35` synthetic):** Majority `14.3%` (F1 `3.6%`), Rules-Only `71.4%` (`25/35`, `[54.9%, 83.7%]`, F1 `70.6%`, ECE `0.1614`), Rules + Mock LLM `94.3%` (`33/35`, `[81.4%, 98.4%]`, F1 `94.2%`, ECE `0.1783`) | `majority_class_none_latest.json`, `rules_only_none_latest.json`, `rules_llm_mock_latest.json` | `majority_class-282e0b3e`, `rules_only-82993bb4`, `rules_llm-a6ee7cc8` | `deterministic` / `mock` pipeline validation (`not pristine`, logged in `docs/limitations.md`); numbers unchanged (`diff = 0.0%` vs `b782074`) |
| **Replayed Kafka Triage (`n=10`):** `10/10` (`9/10` rules, `1` Mock LLM, ECE `0.1390`) | `triage_kafka_rules_only_none_latest.json`, `triage_kafka_rules_llm_mock_latest.json` | `triage_kafka_rules_only-7a4bdf2a`, `triage_kafka_rules_llm-5a82f321` | `kafka_envelope_replay` (**not live broker**; `mock`) |
| **Triage Real Models (`Anthropic Claude` / `Ollama`):** `not yet measured` | `benchmarks/baselines/real_model_baselines.py` + `tests/unit/test_real_model_controls.py` | `run_real_model_benchmarks()` -> `skipped=True` when key missing | `not yet measured` until `ANTHROPIC_API_KEY` or Ollama is provided |
| **Risk Selection Original Simulated (`c037`–`c064`, `n=125` failures):** `73.1%` saved, `97.6%` recall (`[93.2%, 99.2%]`), `2.4%` escape (`3/125`, `[0.8%, 6.8%]`), APFD `0.9612` | `risk_agent_deterministic_latest.json` + baseline comparisons (`risk_*_latest.json`) | `risk_agent-a1536ea2` (`--baseline risk`) | **`is_simulated=True`** scripted 64-commit history; see `ADR-010` |
| **Risk Selection Distribution-Shift (`seed=1337`, `n=138` failures):** `78.0%` saved, `100.0%` recall (`[97.3%, 100.0%]`), `0.0%` escape (`0/138`, `[0.0%, 2.7%]`), APFD `0.9673` | `risk_shift_agent_deterministic_latest.json` + `risk_shift_*_latest.json` | `risk_shift_agent-b48bedb2` (`--baseline risk`) | **`is_simulated=True`** scripted history with drifted paths |
| **Real Repo CLI Functional Demo (`healtriage select`):** `8/71` unit tests selected & passed (`8 passed in 1.34s`) | `src/healtriage/cli.py` + `tests/unit/test_risk_selection.py` | CLI integration run against `HEAD~2..HEAD` | Functional CLI wiring demo only, not a CI savings claim |
| **Test Generation Validation (`n=18` stories, `22` mutant checks):** Full `17/18` (`94.4%`, `[74.2%, 99.0%]`), `22/22` (`100.0%`, `[85.1%, 100.0%]`) DOM kills; Wrong-LLM `12/12` caught (`[75.8%, 100.0%]`), `0` leaked; `3/3` adversarial blocked; `3/3` ambiguous abstained | `gen_full_pipeline_mock_latest.json`, `gen_single_shot_no_gate_mock_latest.json`, `gen_wrong_llm_mock_wrong_latest.json` | `gen_full_pipeline-187381ee`, `gen_single_shot_no_gate-078fefb4`, `gen_wrong_llm-a798eaca` | `mock` pipeline validation, **`not pristine`**; DOM-level faults only |
| **Deterministic Code Review (`n=44` snippets):** Dev `97.6%` F1 (`12.5%` FP `1/8`); Held-Out `100.0%` P/R/F1 (`0.0%` FP `0/8`) | `code_review_rules_deterministic_latest.json` | `code_review-6a58ef65` (`--baseline review`) | `deterministic` AST/regex; held-out **`not pristine`** |
| **Ask-the-Run Q&A (`n=32` std / `n=16` blind paraphrased):** Std `100.0%` (`32/32`, `32/32` verbatim router triggers, `[89.3%, 100.0%]`); Paraphrased `43.8%` (`7/16`, `[23.1%, 66.8%]`; `33.3%` `4/12` answerable, `75.0%` `3/4` unanswerable) | `benchmarks/baselines/qa_baselines.py` + `qa_cases.py` + `qa_paraphrased_cases.py` + `benchmarks.run` (`--baseline qa`) | `benchmark` stdout (`32/32` std, `7/16` para) + `test_real_model_controls.py` | `mock` pipeline validation; std `not pristine`, paraphrased `pristine` |
| **Feedback Loop & Gated Memory (`n=30` dev / `n=84` held-out):** `status=no_change` (`trajectory=[0.85, 0.85]`), `90.5%` heal / `0.0%` false heal, `mem_hits=14`, `mem_assisted=8`, `stale_caught=6/6` | `benchmarks/baselines/feedback_baselines.py` + `tests/unit/test_feedback_loop.py` | `benchmark` stdout (`--baseline feedback`) | **`simulated feedback`** reviewer policy |
| **SauceDemo E2E Stability & Offline Replay GIF:** `31/31` E2E pass (`5/5` consecutive `50/50` post-fix stability); `demo-replay-heal.gif` (`30.0s`, 5 Chromium screenshots of `login.html` + `render_explainability_html`) | `tests/e2e/` + `docs/assets/demo-replay-heal.gif` | `.\scripts\tasks.ps1 test-e2e` (`31 passed`) | Live SauceDemo E2E (`test-e2e`); GIF built from offline replay + `mock` LLM |

---

## 2. Capability & Boundary Verification Audit

| Capability Claim | Verification Method | Limitations / Unverified External Pieces |
| :--- | :--- | :--- |
| **Anti-Oracle-Leakage & Stripped Sandbox Env** | `test_post_action_assertions_never_reference_ground_truth_or_healtriage_gt`, `test_stripped_sandbox_env_and_subprocess_execution`, `test_weak_shallow_control` | Verified under pytest subprocess sandbox on Windows (`>= 80%` unit coverage) |
| **PII Redaction & XSS-Safe Reporting** | `test_sanitizer.py`, `test_explainability_html.py`, `test_weekly_report.py`, `test_mcp_server.py` | Uses synthetic `sk-ant-*` / `ghp_*` canaries only; zero live production data |
| **Hard Real-Model Cost Cap & Loud Verify** | `test_real_model_controls.py` (`CostCapExceededError`, `verify_model()`, `temperature=0`) | Opt-in `--real-model` skips cleanly when `ANTHROPIC_API_KEY` is absent |
| **NumPy Vector Index Fallback (`diff = 0.0%`)** | `KnowledgeStore` (`src/healtriage/knowledge/store.py`) + Phase 3–7 benchmark equivalence | FAISS-free NumPy path unit tests **verified in GitHub Actions run #1** (`bb2579a`, `ubuntu-latest`, Python 3.12); local Windows `_swigfaiss.pyd` parity blocked by App Control |
| **Observability (`Prometheus / Grafana / Redpanda`)** | `test_observability.py` statically validates compose/YAML/JSON against `/metrics` | **`NOT RUNTIME-VERIFIED`** locally (Docker Desktop absent) |
| **GitHub Workflows & Live PR Client** | `.github/workflows/ci.yml` + `DryRunGitHubPRClient` tests (`tests/unit/test_pr_client.py`) | `ci.yml` `quality` job (lint, `mypy 1.20.2`, unit tests incl. FAISS-free path, mock benchmarks) **verified in GitHub Actions run #1** (`bb2579a`, `ubuntu-latest`, Python 3.12); manual `e2e` job, `weekly-report.yml`, and `RestGitHubPRClient` **`NOT RUN ON GITHUB`** |
| **MCP Server (`healtriage-mcp`)** | Stdio FastMCP server & subprocess `AskTheRunClient` tests (`test_mcp_server.py`) | Claude Desktop / Claude Code **`client interop NOT VERIFIED`** |
| **Strict Typechecking (`mypy`)** | Local pure-Python `mypy 1.18.2` (`56` source files clean, zero `# type: ignore`) + GitHub Actions CI | **`mypy 1.20.2` verified in GitHub Actions run #1** (`bb2579a`, `ubuntu-latest`, Python 3.12; local Windows `librt` blocked by App Control) |

---

## 3. Secrets, Local Paths, and Hype Word Scan Results

Scan script (`scan_repo.py`) checked all tracked working-tree files (`git ls-files`) and the full git diff history (`git log --all -p`):

1. **Hype Terms Checked (`production-grade`, `future of qa`, `autonomous`, `self-driving`, `revolutionary`, `world-class`, `state-of-the-art`):**
   - Replaced the single working-tree `"production-grade"` occurrence in `docs/design-decisions/ADR-009-observability-and-kafka-evidence.md:32`. Zero remain in source/docs/launch files (`poetry.lock` third-party upstream descriptions for `transformers` / `sentence-transformers` excluded).
2. **Real Secrets / API Keys:**
   - **Zero real secrets** in working tree or git history. All matches (`sk-ant-1234...`, `ghp_1234...`, `sk-ant-canary-never-leak-to-mcp`, `sk-ant-dummy-secret`) are deliberate synthetic test fixtures verifying redaction, env stripping, and secret-leak rules.
3. **Local Absolute Paths / Workstation Identifiers:**
   - Removed all `4` `file:///C:/Users/...` links from `README.md`. Zero remain in tracked working-tree files.
   - **Git History Note (History NOT Rewritten):** Two earlier commits contain old `file:///C:/Users/<user>/...` Markdown links in `README.md` (`0e9bbec7` and `159d7727`). Per project policy, git history was left intact and these exact commits are reported transparently here rather than rewriting commit history.
